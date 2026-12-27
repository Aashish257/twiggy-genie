import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { orderCount, review, say, signedIn } from './helpers'
import type { User } from './helpers'

const card = (page: Page) => page.getByRole('region', { name: 'Check your order' })
const confirm = (page: Page) => page.getByRole('button', { name: /^Confirm & place order/ })
const isApproval = (body: unknown) => (body as { message?: string }).message === 'Yes'

/** A user who is asked to approve Chicken Noodles for ₹250. */
async function reviewing(page: Page): Promise<User> {
  const user = await signedIn(page)
  await say(page, 'noodles')
  await expect(page.getByText('I added Chicken Noodles')).toBeVisible()
  await review(page)
  await expect(confirm(page)).toBeEnabled()
  return user
}

test('the review shows the real order on every screen, and orders nothing', async ({ page }) => {
  const user = await reviewing(page)
  for (const text of ['Spice Corner', '1 ×', 'Chicken Noodles', '₹250', '25 minutes']) {
    await expect(card(page)).toContainText(text)
  }
  await expect(card(page)).toContainText('Evaluation address, Pune')
  await expect(card(page)).toContainText('Waiting for your approval')
  await expect(card(page)).toContainText('Nothing has been ordered yet.')

  for (const [width, height] of [
    [390, 844],
    [820, 1180],
    [1440, 900],
  ]) {
    await page.setViewportSize({ width, height })
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
    const overflow = await card(page).evaluate((element) => element.scrollWidth - element.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    const [yes, no] = await card(page).getByRole('button').all()
    expect((await yes.boundingBox())!.height).toBe((await no.boundingBox())!.height)
  }
  // Neither opening it, nor Enter, nor a reload is an approval.
  await page.keyboard.press('Enter')
  await page.reload()
  await expect(confirm(page)).toBeEnabled()
  expect(await orderCount(user)).toBe(0)
})

test('a double click orders once, and success waits for the server', async ({ page }) => {
  const user = await reviewing(page)
  let approvals = 0
  let release = () => {}
  const isReleased = new Promise<void>((resolve) => (release = resolve))
  await page.route('**/api/chat/stream', async (route) => {
    if (isApproval(route.request().postDataJSON())) approvals += 1
    await isReleased
    await route.continue()
  })

  await confirm(page).dblclick()

  await expect(page.getByRole('button', { name: 'Sending your approval…' })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Not now' })).toBeDisabled()
  await expect(page.getByText('Order placed')).toBeHidden()
  expect(await orderCount(user)).toBe(0)
  release()
  await expect(page.getByText('Your order is placed.')).toBeVisible()
  await expect(page.getByText('Order placed', { exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Track your order' })).toBeInViewport()
  await expect(page.getByText('No longer active')).toBeAttached()
  await expect(confirm(page)).toBeHidden()
  expect(approvals).toBe(1)
  expect(await orderCount(user)).toBe(1)
  await page.getByRole('link', { name: 'Track your order' }).click()
  await expect(page.getByRole('article', { name: 'Order from Spice Corner' })).toBeVisible()
})

test('"Not now" orders nothing and keeps the cart', async ({ page }) => {
  const user = await reviewing(page)

  await page.getByRole('button', { name: 'Not now' }).click()

  await expect(page.getByText('I did not order anything')).toBeVisible()
  await expect(confirm(page)).toBeHidden()
  await expect(page.getByRole('link', { name: 'Track your order' })).toBeHidden()
  expect(await orderCount(user)).toBe(0)
  expect((await user.api.get('/cart')).items).toMatchObject([{ quantity: 1 }])
})

test('an expired preview must be reviewed again', async ({ page }) => {
  await page.clock.install()
  const user = await reviewing(page)

  await page.clock.fastForward('05:01')

  await expect(card(page)).toContainText('This preview has expired')
  await expect(confirm(page)).toBeHidden()
  // The clock of this browser is now wrong, and the new preview is valid all the same.
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(confirm(page)).toBeEnabled()
  expect(await orderCount(user)).toBe(0)
})

test('a cart that changed elsewhere is refused, and can be reviewed again', async ({ page }) => {
  const user = await reviewing(page)
  await user.api.post('/cart/items', { dish_id: 'D9001' })

  await confirm(page).click()

  await expect(page.getByText(/Nothing was ordered\. Since the preview, your cart/)).toBeVisible()
  await expect(page.getByText('Order placed')).toBeHidden()
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(page.getByRole('button', { name: 'Confirm & place order · ₹350' })).toBeEnabled()
  expect(await orderCount(user)).toBe(0)
})

test('after a reload, a changed cart or address needs a new preview', async ({ page }) => {
  const user = await reviewing(page)
  await user.api.post('/cart/items', { dish_id: 'D9001' })
  await page.reload()
  await expect(card(page)).toContainText('has changed since this preview')
  await expect(confirm(page)).toBeHidden()
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(confirm(page)).toBeEnabled()

  await page.request.patch('/api/profile', {
    headers: { Authorization: `Bearer ${user.token}` },
    data: { delivery_address: '99 New Road' },
  })
  await page.reload()
  await expect(card(page)).toContainText('has changed since this preview')
  await expect(confirm(page)).toBeHidden()
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(card(page)).toContainText('99 New Road')
  await expect(confirm(page)).toBeEnabled()
  expect(await orderCount(user)).toBe(0)
})

test('an approval that was already used elsewhere does not order again', async ({ page }) => {
  const user = await reviewing(page)
  const conversation = await page.evaluate(() => sessionStorage.getItem('twiggy.conversation'))
  await user.api.post('/chat', { message: 'yes', conversation_id: conversation })
  expect(await orderCount(user)).toBe(1)

  await confirm(page).click()

  await expect(page.getByRole('alert')).toContainText('This conversation has moved on')
  await expect(confirm(page)).toBeHidden()
  expect(await orderCount(user)).toBe(1)
})

test('an approval whose answer is lost is checked, not repeated', async ({ page, context }) => {
  const user = await reviewing(page)
  let approvals = 0
  // The server gets the approval, but the browser never gets an answer.
  await page.route('**/api/chat/stream', async (route) => {
    approvals += 1
    void page.request.post('/api/chat/stream', {
      data: route.request().postDataJSON() as object,
      headers: { Authorization: `Bearer ${user.token}` },
    })
    await context.setOffline(true)
    await route.abort('connectionreset')
  })
  await confirm(page).click()
  await expect(page.getByText('Connection lost. Reconnecting…')).toBeVisible()
  await expect(page.getByText('Order placed')).toBeHidden()
  await context.setOffline(false)

  await expect(page.getByText('Your order is placed.')).toBeVisible({ timeout: 15_000 })
  expect(approvals).toBe(1)
  expect(await orderCount(user)).toBe(1)
})
