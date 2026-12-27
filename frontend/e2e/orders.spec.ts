import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { review, signedIn } from './helpers'
import type { User } from './helpers'

async function placeOrder(user: User): Promise<void> {
  await user.api.post('/cart/items', { dish_id: 'D9001' })
  const preview = (await user.api.post('/orders/preview')) as { confirmation_id: string }
  await user.api.post('/orders', { confirmation_id: preview.confirmation_id })
}

async function check(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
  const overflow = await page
    .locator('main')
    .evaluate((main) => main.scrollWidth - main.clientWidth)
  expect(overflow, 'nothing is wider than the page').toBeLessThanOrEqual(0)
}

test('without orders, the page leads to the chat', async ({ page }) => {
  await signedIn(page)
  await page.goto('/orders')
  await expect(page.getByRole('heading', { name: 'No orders yet' })).toBeVisible()
  await check(page)

  await page.getByRole('link', { name: 'Ask Genie for food' }).click()

  await expect(page).toHaveURL('/')
})

test('a cancelled order moves to the history', async ({ page }) => {
  const user = await signedIn(page)
  await placeOrder(user)
  await page.goto('/orders')
  const active = page.getByRole('region', { name: 'Active orders' })
  await active.getByRole('button', { name: 'Cancel order' }).click()
  await page.getByRole('button', { name: 'Yes, cancel order' }).click()

  const history = page.getByRole('region', { name: 'Order history' })
  await expect(history).toContainText('Nothing will be delivered')
  await expect(active).toBeHidden()
  await placeOrder(user)
  await page.reload()
  await expect(active.getByRole('article')).toHaveCount(1)
  await expect(history.getByRole('article')).toHaveCount(1)
  for (const width of [320, 768, 1440]) {
    await page.setViewportSize({ width, height: 800 })
    await check(page)
  }
})

test('orders that cannot be loaded can be asked for again', async ({ page }) => {
  await signedIn(page)
  await page.route('**/api/orders?*', (route) => route.abort())
  await page.goto('/orders')
  await expect(page.getByRole('alert')).toContainText('Your orders could not be loaded')
  await check(page)

  await page.unroute('**/api/orders?*')
  await page.getByRole('button', { name: 'Try again' }).click()

  await expect(page.getByRole('heading', { name: 'No orders yet' })).toBeVisible()
})

test('a lost answer to a cancellation is repaired with the real status', async ({ page }) => {
  const user = await signedIn(page)
  await placeOrder(user)
  await page.goto('/orders')
  let sent = 0
  await page.route('**/cancel', async (route) => {
    sent += 1
    await route.fetch()
    await route.abort('connectionreset')
  })

  await page.getByRole('button', { name: 'Cancel order' }).click()
  await page.getByRole('button', { name: 'Yes, cancel order' }).dblclick()

  const notice = page.getByRole('status').filter({ hasText: 'is cancelled' })
  await expect(notice).toBeVisible()
  await expect(page.locator('.orders-result')).toBeFocused()
  await expect(page.getByRole('region', { name: 'Order history' })).toBeVisible()
  expect(sent).toBe(1)
  await page.reload()
  await expect(page.getByRole('article')).toContainText('Nothing will be delivered')
})

test('a placed order can still be tracked after a reload', async ({ page }) => {
  const user = await signedIn(page)
  await user.api.post('/cart/items', { dish_id: 'D9004', quantity: 2 })
  await page.reload()
  await review(page)
  await page.getByRole('button', { name: 'Confirm & place order · ₹500' }).click()
  const card = page.getByRole('region', { name: 'Order placed' })
  await expect(card).toContainText('₹500')

  await page.reload()

  const { orders } = (await user.api.get('/orders')) as unknown as { orders: { id: string }[] }
  for (const text of ['Spice Corner', '2 ×', '₹250 each', '₹500', '25 minutes', orders[0].id]) {
    await expect(card).toContainText(text)
  }
  await check(page)
  await card.getByRole('link', { name: 'Track your order' }).click()
  await expect(page.getByRole('article', { name: 'Order from Spice Corner' })).toContainText(orders[0].id)
})

for (const [width, height] of [
  [360, 800],
  [390, 844],
  [768, 1024],
  [1440, 900],
]) {
  test(`the cancel question and its result at ${width} × ${height}`, async ({ page }) => {
    const user = await signedIn(page)
    await placeOrder(user)
    await page.setViewportSize({ width, height })
    await page.goto('/orders')
    await page.getByRole('button', { name: 'Cancel order' }).click()
    const dialog = page.getByRole('dialog', { name: 'Cancel this order?' })
    await expect(dialog.getByRole('button', { name: 'Keep order' })).toBeFocused()
    await expect(dialog.getByRole('button', { name: 'Yes, cancel order' })).toBeInViewport()
    await check(page)

    await page.keyboard.press('Escape')
    await expect(page.getByRole('button', { name: 'Cancel order' })).toBeFocused()
    await page.keyboard.press('Enter')
    await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')

    await expect(page.locator('.orders-result')).toContainText('is cancelled')
    await check(page)
  })
}
