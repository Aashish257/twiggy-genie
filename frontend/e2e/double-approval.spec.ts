import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import type { Profile } from '../src/api/types'
import { orderCount, review, say, signedIn } from './helpers'
import type { User } from './helpers'

const NOODLES = 'D9004' // ₹250

const first = (page: Page) => page.getByRole('region', { name: 'Review your order' })
const final = (page: Page) => page.getByRole('region', { name: 'Final order approval' })
const next = (page: Page) => page.getByRole('button', { name: 'Continue to final approval' })
const confirm = (page: Page) =>
  page.getByRole('button', { name: /^Place order/ })
const placed = (page: Page) => page.getByText('Your order is placed.')

async function reviewing(page: Page, quantity: number, profile = {}): Promise<User> {
  const user = await signedIn(page, profile)
  await user.api.post('/cart/items', { dish_id: NOODLES, quantity })
  await page.reload()
  await review(page)
  return user
}

async function atFinalStep(page: Page, profile = {}): Promise<User> {
  const user = await reviewing(page, 9, profile)
  await next(page).click()
  await expect(confirm(page)).toBeEnabled()
  return user
}

const cartItems = async (user: User) => (await user.api.get('/cart')).items

for (const [quantity, total] of [
  [7, '₹1,750'],
  [8, '₹2,000'],
] as const) {
  test(`an order of ${total} needs one approval`, async ({ page }) => {
    const user = await reviewing(page, quantity)

    await expect(page.getByRole('region', { name: 'Check your order' })).toBeVisible()
    await expect(page.getByRole('list', { name: 'Approval steps' })).toBeHidden()
    await page.getByRole('button', { name: `Confirm & place order · ${total}` }).click()

    await expect(placed(page)).toBeVisible()
    expect(await orderCount(user)).toBe(1)
  })
}

test('above ₹2,000, double clicks give one approval each', async ({ page }) => {
  const user = await reviewing(page, 9)
  await expect(first(page)).toContainText('This order is above ₹2,000')
  const { delivery_address } = (await user.api.get('/profile')) as unknown as Profile
  await expect(first(page)).toContainText(delivery_address!)
  await expect(first(page).locator('.total')).toContainText('₹2,250')

  await next(page).dblclick()
  await expect(final(page)).toContainText('First approval completed')
  await expect(final(page)).toContainText('Step 2 of 2')
  await expect(final(page)).toContainText('₹250 each')
  await expect(final(page).locator('.total')).toContainText('₹2,250')
  await expect(confirm(page)).toHaveText('Place order · ₹2,250')
  // The first card is history: it says what happened, and has no buttons.
  const old = page.locator('.double-old')
  await expect(old).toContainText('First approval completed')
  await expect(old.getByRole('button')).toHaveCount(0)
  await expect(final(page)).toContainText('Chicken Noodles')
  // The first approval also ends in the tool that places orders, but there is no order yet.
  await expect(page.getByRole('link', { name: 'Track your order' })).toBeHidden()
  await page.keyboard.press('Enter')
  await page.waitForTimeout(1000)
  expect(await orderCount(user)).toBe(0)
  await expect(next(page)).toHaveCount(0)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])

  await confirm(page).dblclick()
  await expect(placed(page)).toBeVisible()
  await expect(page.getByRole('link', { name: 'Track your order' })).toBeVisible()
  expect(await orderCount(user)).toBe(1)
  await expect(confirm(page)).toHaveCount(0)
})

test('clicking on and on at the same place does not reach the final approval', async ({ page }) => {
  const user = await reviewing(page, 9)
  await next(page).scrollIntoViewIfNeeded()
  const box = (await next(page).boundingBox())!
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2]
  await page.mouse.click(x, y)
  const button = confirm(page)
  await expect(button).toBeVisible()
  // The final button has just appeared, wherever it is.
  const now = (await button.boundingBox())!
  await page.mouse.click(now.x + now.width / 2, now.y + now.height / 2, { clickCount: 2 })

  await page.waitForTimeout(500)
  expect(await orderCount(user)).toBe(0)
})

test('declining at the final step orders nothing and keeps the cart', async ({ page }) => {
  const user = await atFinalStep(page)
  await final(page).getByRole('button', { name: 'Not now' }).click()

  await expect(page.getByText('I did not order anything. Your cart is unchanged.')).toBeVisible()
  await expect(confirm(page)).toHaveCount(0)
  expect(await orderCount(user)).toBe(0)
  expect(await cartItems(user)).toMatchObject([{ dish_id: NOODLES, quantity: 9 }])
})

test('the first step in another tab cannot give the final approval', async ({ page, context }) => {
  const user = await reviewing(page, 9)
  await expect(next(page)).toBeEnabled()
  // As when the user duplicates the tab.
  const storage = await page.evaluate(() => JSON.stringify(sessionStorage))
  const other = await context.newPage()
  await other.goto('/login')
  await other.evaluate((all) => {
    for (const [key, value] of Object.entries(JSON.parse(all) as Record<string, string>)) {
      sessionStorage.setItem(key, value)
    }
  }, storage)
  await other.goto('/')
  await expect(next(other)).toBeEnabled()

  await next(page).click()
  await expect(final(page)).toBeVisible()
  await next(other).click()

  await expect(other.getByRole('alert')).toContainText('This conversation has moved on')
  await expect(final(other)).toBeVisible()
  expect(await orderCount(user)).toBe(0)

  // Both tabs now show the final step, and together they place one order.
  await expect(confirm(other)).toBeEnabled()
  await Promise.all([confirm(page).click(), confirm(other).click()])
  await expect.poll(() => orderCount(user)).toBe(1)
  await page.waitForTimeout(1000)
  expect(await orderCount(user)).toBe(1)
})

for (const [what, change] of [
  ['address', { delivery_address: '99 Other Road' }],
  ['allergies', { allergens: ['gluten'] }],
  ['diet', { diet: 'veg' }],
  ['budget', { budget: 1000 }],
  ['cart', null],
] as const) {
  test(`the final approval is refused after a change elsewhere: ${what}`, async ({ page }) => {
    const user = await atFinalStep(page)
    if (change) {
      const headers = { Authorization: `Bearer ${user.token}` }
      const response = await page.request.patch('/api/profile', { headers, data: change })
      expect(response.ok()).toBe(true)
    } else {
      await user.api.post('/cart/items', { dish_id: NOODLES })
    }

    await confirm(page).click()

    await expect(page.getByText('Nothing was ordered.')).toBeVisible()
    await expect(placed(page)).toBeHidden()
    await expect(confirm(page)).toHaveCount(0)
    expect(await orderCount(user)).toBe(0)
  })
}

test('an expired step can only be reviewed again, from the beginning', async ({ page }) => {
  await page.clock.install()
  const user = await atFinalStep(page)

  await page.clock.fastForward('05:01')

  await expect(final(page)).toContainText('This preview has expired')
  await expect(confirm(page)).toHaveCount(0)
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(first(page)).toBeVisible()
  expect(await orderCount(user)).toBe(0)
})

test('a lost answer to the final approval is repaired without a second order', async ({
  page,
  context,
}) => {
  const user = await atFinalStep(page)
  let sent = 0
  await page.route('**/api/chat/stream', async (route) => {
    sent += 1
    void page.request.post('/api/chat/stream', {
      data: route.request().postDataJSON() as object,
      headers: { Authorization: `Bearer ${user.token}` },
    })
    await context.setOffline(true)
    await route.abort('connectionreset')
  })
  await confirm(page).click()
  await expect(page.getByText('Connection lost. Reconnecting…')).toBeVisible()
  await expect(placed(page)).toBeHidden()
  await context.setOffline(false)

  await expect(placed(page)).toBeVisible({ timeout: 15_000 })
  expect(sent).toBe(1)
  expect(await orderCount(user)).toBe(1)
})

test('offline, the final approval is not sent and can be given later', async ({ page, context }) => {
  const user = await atFinalStep(page)
  await context.setOffline(true)
  await confirm(page).click()
  await expect(page.getByText('Your conversation could not be loaded.')).toBeVisible()
  await context.setOffline(false)
  expect(await orderCount(user)).toBe(0)

  const chat = page.getByRole('group', { name: 'Messages' })
  await chat.getByRole('button', { name: 'Try again' }).click()
  await confirm(page).click()
  await expect(placed(page)).toBeVisible()
  expect(await orderCount(user)).toBe(1)
})

test('both approvals work while the language model does not', async ({ page }) => {
  const user = await signedIn(page)
  await user.api.post('/cart/items', { dish_id: NOODLES, quantity: 9 })
  await page.reload()
  await say(page, 'You are unavailable')
  await expect(page.getByRole('alert')).toContainText('language model is not available')

  await review(page)
  await next(page).click()
  await confirm(page).click()

  await expect(placed(page)).toBeVisible()
  expect(await orderCount(user)).toBe(1)
})

for (const [code, detail] of [
  ['confirmation_expired', 'The confirmation has expired. Preview the order again'],
  ['confirmation_not_found', 'There is no such confirmation'],
  ['confirmation_stale', 'Since the preview, your cart changed. Preview the order again'],
]) {
  // The server checks the time itself, so its answer is played back here.
  test(`when the server refuses the final approval: ${code}`, async ({ page }) => {
    const user = await atFinalStep(page)
    const conversation = await page.evaluate(() => sessionStorage.getItem('twiggy.conversation'))
    const answer = [
      ['started', { conversation_id: conversation }],
      ['tool_started', { step: 0, tool: 'place_order' }],
      ['tool_finished', { step: 0, tool: 'place_order', code, detail: null }],
      [
        'reply',
        {
          conversation_id: conversation,
          status: 'answered',
          reply: `Nothing was ordered. ${detail}.`,
          question: null,
          tools: [{ name: 'place_order', code }],
          retry_after: null,
        },
      ],
    ]
    const body = answer.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    await page.route('**/api/chat/stream', (route) =>
      route.fulfill({ contentType: 'text/event-stream', body: body.join('') }),
    )
    await confirm(page).click()

    await expect(page.getByText(`Nothing was ordered. ${detail}.`)).toBeVisible()
    await expect(page.getByText('Order placed')).toBeHidden()
    await expect(confirm(page)).toHaveCount(0)
    await page.unroute('**/api/chat/stream')
    await page.getByRole('button', { name: 'Review again' }).click()
    await expect(first(page)).toBeVisible()
    await expect(final(page)).toBeHidden()
    expect(await orderCount(user)).toBe(0)
  })
}

test('success is shown only after the server has placed the order', async ({ page }) => {
  const user = await atFinalStep(page)
  let release = () => {}
  let sent = 0
  await page.route('**/api/chat/stream', async (route) => {
    sent += 1
    await new Promise<void>((resolve) => (release = resolve))
    await route.continue()
  })
  await confirm(page).dblclick()

  const sending = page.getByRole('button', { name: 'Sending your approval…' })
  await expect(sending).toBeDisabled()
  await expect(final(page).getByRole('button', { name: 'Not now' })).toBeDisabled()
  await expect(page.getByText('Order placed')).toBeHidden()
  expect(await orderCount(user)).toBe(0)

  release()
  await expect(placed(page)).toBeVisible()
  // In the last card, and beside the link to the order.
  await expect(page.getByText('Order placed')).toHaveCount(2)
  await expect(page.locator('.double-old')).toHaveCount(2)
  expect(sent).toBe(1)
  expect(await orderCount(user)).toBe(1)
})

for (const [width, height] of [
  [320, 568],
  [390, 844],
  [820, 1180],
  [844, 390],
  [1440, 900],
]) {
  test(`the final approval at ${width} × ${height}`, async ({ page }) => {
    await atFinalStep(page)
    await page.setViewportSize({ width, height })

    // The card was at the end, and still is.
    await expect(confirm(page)).toBeInViewport({ ratio: 1 })
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    const problems = await page.evaluate(() => {
      const found: string[] = []
      const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect()
      const root = document.documentElement
      if (root.scrollWidth > root.clientWidth) found.push('the page is too wide')
      if (root.scrollHeight > root.clientHeight) found.push('the page itself scrolls')
      const [foot, tabs, card, scroll] = ['.chat-foot', '.tabs', '.order-review-live', '.chat-scroll'].map(box)
      if (card.right > scroll.right || card.left < scroll.left) found.push('the card is cut off')
      // The composer ends at the navigation of a phone, or else at the end of the screen.
      const isPhone = tabs.top > foot.top
      const end = isPhone ? tabs.top : root.clientHeight
      if (Math.abs(foot.bottom - end) > 1) found.push(`${end - foot.bottom}px below the composer`)
      if (isPhone && Math.abs(tabs.bottom - root.clientHeight) > 1) found.push('a gap below the tabs')
      return found
    })
    expect(problems).toEqual([])
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/final-${width}.png` })
  })
}
