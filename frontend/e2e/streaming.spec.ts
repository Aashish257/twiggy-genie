import { createServer } from 'node:http'
import type { Server, ServerResponse } from 'node:http'
import type { AddressInfo } from 'node:net'
import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { say, signedIn } from './helpers'

/**
 * Stands in for the chat endpoints, so that a test decides when each event is sent and when a
 * connection breaks. The page reads it over a real connection. All else is the real backend.
 */
class FakeStream {
  requests: string[] = []
  #connections: ServerResponse[] = []
  #server: Server = createServer((request, response) => {
    this.requests.push(request.method!)
    response.writeHead(200, { 'Content-Type': 'text/event-stream' })
    response.flushHeaders()
    this.#connections.push(response)
  })

  async open(page: Page): Promise<void> {
    await new Promise<void>((resolve) => this.#server.listen(0, '127.0.0.1', resolve))
    const url = `http://127.0.0.1:${(this.#server.address() as AddressInfo).port}/`
    await page.route(/\/api\/chat\/(stream|turns\/)/, (route) => route.continue({ url }))
  }

  /** Wait for a connection, counted from 1. */
  async connected(number = 1): Promise<void> {
    await expect.poll(() => this.requests.length, { timeout: 20_000 }).toBe(number)
  }

  send(event: string, data: object = {}): void {
    this.#connections.at(-1)!.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
  }

  start(): void {
    this.send('started', { conversation_id: '11111111-1111-4111-8111-111111111111' })
  }

  tool(step: number, tool: string, result?: { code?: string; detail?: string }): void {
    if (!result) this.send('tool_started', { step, tool })
    else this.send('tool_finished', { step, tool, code: null, detail: null, ...result })
  }

  reply(reply: string, other: object = {}): void {
    const conversation_id = '11111111-1111-4111-8111-111111111111'
    const usual = { conversation_id, status: 'answered', question: null, retry_after: null }
    this.send('reply', { ...usual, reply, ...other })
    this.#connections.at(-1)!.end()
  }

  cut(): void {
    this.#connections.at(-1)!.destroy()
  }

  close(): void {
    this.#server.closeAllConnections()
    this.#server.close()
  }
}

let genie: FakeStream

test.beforeEach(async ({ page }) => {
  await signedIn(page)
  genie = new FakeStream()
  await genie.open(page)
})

test.afterEach(() => genie.close())

const steps = (page: Page) => page.getByRole('list', { name: 'Steps' })

test('each step appears when its event arrives, and is folded away at the end', async ({ page }) => {
  await say(page, 'Noodles')
  await genie.connected()
  await expect(page.getByText('Contacting Genie…')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Genie', exact: true })).toBeVisible()

  genie.start()
  genie.send('thinking')
  await expect(page.getByText('Thinking…')).toBeVisible()
  await expect(steps(page).getByRole('listitem')).toHaveCount(1)

  genie.tool(0, 'search_restaurants')
  await expect(page.getByText('Finding restaurants…')).toBeVisible()
  await expect(page.locator('.spinner')).toBeVisible()
  await expect(page.getByText('Thinking…')).toBeHidden()

  genie.tool(0, 'search_restaurants', { detail: '12 restaurants' })
  await expect(page.getByText('12 restaurants')).toBeVisible()
  genie.tool(1, 'add_to_cart')
  genie.tool(1, 'add_to_cart', { code: 'over_budget' })
  await expect(steps(page)).toContainText('Not completed: Updating your cart')
  await expect(page.getByText('It is above your budget')).toBeVisible()

  genie.reply('That is above your budget.')
  await expect(page.getByText('That is above your budget.')).toBeVisible()
  await expect(steps(page)).toBeHidden()
  const summary = page.locator('.activity summary')
  await expect(summary).toHaveText('Activity2 steps, 1 not completed')
  await summary.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByText('12 restaurants')).toBeVisible()
  expect(genie.requests).toEqual(['POST'])
})

test('an interrupted stream continues without repeating anything', async ({ page }) => {
  await say(page, 'Noodles')
  await genie.connected()
  genie.start()
  genie.tool(0, 'search_restaurants')
  genie.tool(0, 'search_restaurants', { detail: '12 restaurants' })
  await expect(page.getByText('12 restaurants')).toBeVisible()
  genie.cut()

  await expect(page.getByText('Connection lost. Reconnecting…')).toBeVisible()
  await expect(page.getByText('12 restaurants')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send', exact: true })).toBeDisabled()

  await genie.connected(2)
  genie.start()
  genie.tool(0, 'search_restaurants')
  genie.tool(0, 'search_restaurants', { detail: '12 restaurants' })
  genie.reply('Here you are.')
  await expect(page.getByText('Here you are.')).toBeVisible()
  await expect(page.locator('.activity summary')).toHaveText('Activity1 step')
  expect(genie.requests).toEqual(['POST', 'GET'])
})

test('a failure keeps the conversation, and no step looks as if it still runs', async ({ page }) => {
  await say(page, 'Hello')
  await genie.connected()
  genie.start()
  genie.reply('Hello there.')
  await expect(page.getByText('Hello there.')).toBeVisible()

  await say(page, 'Noodles')
  await genie.connected(2)
  genie.start()
  genie.tool(0, 'get_menu')
  genie.send('failed', { code: null, detail: 'Something went wrong while answering' })

  await expect(page.getByRole('alert')).toContainText('Something went wrong')
  await expect(page.getByText('No result received')).toBeVisible()
  await expect(page.locator('.spinner')).toHaveCount(0)
  await expect(page.getByText('Hello there.')).toBeVisible()
  await expect(page.getByLabel('Message to Genie')).toBeEditable()
})

test('a turn that took too long says so', async ({ page }) => {
  await say(page, 'Noodles')
  await genie.connected()
  genie.start()
  genie.tool(0, 'get_menu')
  genie.reply('That took too long, so I stopped.', { status: 'timed_out' })

  await expect(page.locator('.notice')).toHaveText('That took too long, so I stopped.')
  await expect(page.locator('.activity summary')).toHaveText('Activity1 step, 1 not completed')
})

test('a slow answer is explained', async ({ page }) => {
  await say(page, 'Noodles')
  await genie.connected()
  genie.start()
  genie.send('thinking')

  await expect(page.getByText('This is taking longer than usual.')).toBeVisible({ timeout: 13_000 })
  genie.reply('Here you are.')
  await expect(page.getByText('This is taking longer than usual.')).toBeHidden()
})

test('the animation stops for people who prefer less motion', async ({ page }) => {
  const animations = () => page.evaluate(() => document.getAnimations().length)
  await say(page, 'Noodles')
  await genie.connected()
  await expect(page.locator('.dots')).toBeVisible()
  await expect.poll(animations).toBeGreaterThan(0)

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect.poll(animations).toBe(0)
  await expect(page.getByText('Contacting Genie…')).toBeVisible()
})

const LONG = Array.from({ length: 40 }, (_, i) => `Line ${i + 1}`).join('\n')

test('a long conversation follows new steps, unless the user reads further up', async ({ page }) => {
  const scroll = page.locator('.chat-scroll')
  const rest = () => scroll.evaluate((e) => e.scrollHeight - e.clientHeight - e.scrollTop)
  await say(page, 'Tell me a lot')
  await genie.connected()
  genie.start()
  genie.reply(LONG)
  await expect(page.getByText('Line 40')).toBeInViewport()

  await say(page, 'Noodles')
  await genie.connected(2)
  genie.start()
  genie.tool(0, 'search_restaurants')
  await expect(page.getByText('Finding restaurants…')).toBeInViewport({ ratio: 1 })
  await expect.poll(rest).toBeLessThan(2)

  await scroll.evaluate((element) => element.scrollTo(0, 0))
  await page.waitForTimeout(100)
  genie.tool(0, 'search_restaurants', { detail: '12 restaurants' })
  await expect(page.getByText('12 restaurants')).toBeAttached()
  await page.waitForTimeout(100)
  expect(await scroll.evaluate((element) => element.scrollTop)).toBe(0)

  genie.reply('Here you are.')
  await expect(page.getByText('Here you are.')).toBeAttached()
  await say(page, 'Thanks')
  await expect.poll(rest).toBeLessThan(2)
})

for (const [width, height] of [
  [320, 568],
  [390, 844],
  [768, 1024],
  [844, 390],
  [1440, 900],
]) {
  test(`the working chat at ${width} × ${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await say(page, 'Tell me a lot')
    await genie.connected()
    genie.start()
    genie.reply(LONG)
    await say(page, 'Noodles')
    await genie.connected(2)
    genie.start()
    genie.tool(0, 'search_restaurants', { detail: '12 restaurants' })
    genie.tool(1, 'get_menu', { detail: `${'AVeryLongRestaurantName'.repeat(4)}, 48 dishes` })
    genie.tool(2, 'add_to_cart', { code: 'different_restaurant' })
    genie.tool(3, 'view_cart')
    await expect(page.getByText('Checking your cart…')).toBeInViewport({ ratio: 1 })
    await check(page)

    genie.reply('I cannot check for this allergy: sesame.')
    await expect(page.getByText('I cannot check for this allergy')).toBeInViewport({ ratio: 1 })
    await page.locator('.activity summary').click()
    await check(page)
  })
}

/** Accessible, not too wide, and the composer and navigation are visible beside the messages. */
async function check(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
  const problems = await page.evaluate(() => {
    const found: string[] = []
    const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect()
    const { clientWidth, clientHeight, scrollWidth, scrollHeight } = document.documentElement
    if (scrollWidth > clientWidth) found.push('the page is too wide')
    if (scrollHeight > clientHeight) found.push('the page itself scrolls')
    const messages = document.querySelector('.chat-scroll')!
    if (messages.scrollWidth > messages.clientWidth) found.push('the messages are too wide')
    const [foot, tabs] = [box('.chat-foot'), box('.tabs')]
    if (messages.getBoundingClientRect().bottom > foot.top + 0.5) found.push('messages overlap')
    if (foot.bottom > clientHeight + 0.5) found.push('the composer is cut off')
    if (tabs.bottom > clientHeight + 0.5 || tabs.height === 0) found.push('no navigation')
    if (tabs.top > foot.top && foot.bottom > tabs.top + 0.5) found.push('the tabs cover it')
    return found
  })
  expect(problems).toEqual([])
}
