import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { openCart, say, signedIn } from './helpers'
import type { User } from './helpers'

const NOODLES = 'D9004' // ₹250
const RICE = 'D9001' // ₹100
const PRAWNS = 'D9006' // ₹350

/** Fill the cart, and open the page again so that it shows it. */
async function fill(page: Page, user: User, items: Record<string, number>): Promise<void> {
  for (const [dish_id, quantity] of Object.entries(items)) {
    await user.api.post('/cart/items', { dish_id, quantity })
  }
  await page.reload()
}

async function changeProfile(page: Page, { token }: User, data: object): Promise<void> {
  const headers = { Authorization: `Bearer ${token}` }
  expect((await page.request.patch('/api/profile', { headers, data })).ok()).toBe(true)
}

/** Whether the cart covers the chat, instead of being beside it. */
const isCovering = (page: Page) => page.viewportSize()!.width <= 896
const button = (cart: Locator, name: string | RegExp) => cart.getByRole('button', { name })

test('Genie fills the cart, and the user changes it', async ({ page }) => {
  const user = await signedIn(page)
  await say(page, 'noodles')
  await expect(page.getByText('I added')).toBeVisible()
  const cart = await openCart(page)
  await expect(cart.getByRole('heading', { name: 'Spice Corner' })).toBeVisible()
  await expect(cart.getByText('1 item', { exact: true })).toBeVisible()
  await expect(cart.getByText('₹250 each')).toBeVisible()
  await expect(cart.getByText('budget')).toHaveCount(0)
  await expect(button(cart, 'One less')).toBeDisabled()

  const more = button(cart, 'One more Chicken Noodles')
  await more.click()
  await expect(cart.locator('output')).toHaveText('2')
  await expect(cart.locator('.total')).toContainText('₹500')
  await expect(cart.getByText('2 items', { exact: true })).toBeVisible()
  // The keyboard stays where it was.
  await expect(more).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(cart.locator('output')).toHaveText('3')
  await button(cart, 'One less Chicken Noodles').click()
  await expect(cart.locator('.total')).toContainText('₹500')
  expect((await user.api.get('/cart')).items).toMatchObject([{ quantity: 2 }])

  await button(cart, 'Remove Chicken Noodles').click()
  await expect(cart.getByRole('heading', { name: 'Your cart is empty' })).toBeVisible()
  await expect(cart.getByRole('heading', { name: 'Your cart', exact: true })).toBeFocused()
  await expect(button(cart, 'Review order')).toHaveCount(0)
})

test('clearing the cart has to be confirmed', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [NOODLES]: 1, [RICE]: 2 })
  const cart = await openCart(page)
  const question = page.getByRole('dialog', { name: 'Clear your cart?' })

  await button(cart, 'Clear cart').click()
  await expect(question).toContainText('This removes 3 items from Spice Corner.')
  await page.keyboard.press('Escape')
  await expect(question).toBeHidden()
  await expect(button(cart, 'Clear cart')).toBeFocused() // Only the question has closed.

  await button(cart, 'Clear cart').click()
  await question.getByRole('button', { name: 'Keep cart' }).click()
  await expect(cart.locator('.total')).toContainText('₹450')
  expect((await user.api.get('/cart')).items).toHaveLength(2)

  await button(cart, 'Clear cart').click()
  await question.getByRole('button', { name: 'Yes, clear cart' }).click()
  await expect(cart).toContainText('Your cart is empty')
  expect((await user.api.get('/cart')).items).toEqual([])
})

test('quick clicks change the cart only once each', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 1 })
  const cart = await openCart(page)
  let requests = 0
  await page.route('**/api/cart/items/*', async (route) => {
    requests += 1
    await new Promise((resolve) => setTimeout(resolve, 400))
    await route.continue()
  })
  await button(cart, 'One more').evaluate((one: HTMLElement) => {
    for (let i = 0; i < 5; i += 1) one.click()
  })
  await expect(cart.getByText('Updating…')).toBeVisible()
  await expect(button(cart, 'Review order')).toBeDisabled()
  await button(cart, 'Remove').evaluate((one: HTMLElement) => one.click())
  await expect(cart.locator('output')).toHaveText('2')
  await expect(button(cart, 'Review order')).toBeEnabled()
  expect(requests).toBe(1)
})

test('while Genie works, the cart waits', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 1 })
  await say(page, 'slow noodles')
  const cart = await openCart(page)
  await expect(cart.getByText('Genie is working.')).toBeVisible()
  await expect(button(cart, 'One more Plain Rice')).toBeDisabled()
  await expect(button(cart, 'Remove Plain Rice')).toBeDisabled()
  await expect(button(cart, 'Review order')).toBeDisabled()
  // What Genie adds appears without doing anything.
  await expect(cart.getByText('Chicken Noodles', { exact: true })).toBeVisible({ timeout: 15_000 })
  await expect(cart.locator('.total')).toContainText('₹350')
  await expect(button(cart, 'One more Plain Rice')).toBeEnabled({ timeout: 10_000 })
})

test('the budget that is left, and a refused change', async ({ page }) => {
  const user = await signedIn(page, { budget: 600 })
  await fill(page, user, { [NOODLES]: 2 })
  let cart = await openCart(page)
  await expect(cart.getByText('₹100 left of your ₹600 budget')).toBeVisible()
  await button(cart, 'One more').click()
  await expect(cart.getByRole('alert')).toContainText('over your budget')
  await expect(cart.locator('output')).toHaveText('2')
  await button(cart, 'One less').click()
  await expect(cart.getByRole('alert')).toHaveCount(0)
  await expect(cart.getByText('₹350 left of your ₹600 budget')).toBeVisible()

  // A budget that was lowered later.
  await fill(page, user, { [NOODLES]: 1 })
  await changeProfile(page, user, { budget: 300 })
  await page.reload()
  cart = await openCart(page)
  await expect(cart.getByText('₹200 over your ₹300 budget')).toBeVisible()
  await expect(button(cart, 'Review order')).toBeDisabled()
  await expect(button(cart, 'One more')).toBeDisabled()
  await button(cart, 'One less').click()
  await expect(cart.getByText('₹50 left of your ₹300 budget')).toBeVisible()
  await expect(button(cart, 'Review order')).toBeEnabled()
})

test('dishes that no longer fit can always be removed', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [NOODLES]: 1, [PRAWNS]: 1, [RICE]: 1 })
  await changeProfile(page, user, { allergens: ['soy'] })
  await page.reload()
  if (isCovering(page)) {
    await expect(page.getByRole('button', { name: /Needs your attention/ })).toBeVisible()
  }
  let cart = await openCart(page)
  const noodles = cart.getByRole('listitem').filter({ hasText: 'Chicken Noodles' })
  await expect(noodles).toContainText('Chicken Noodles contains soy')
  await expect(cart).not.toContainText(NOODLES) // Names, not IDs.
  await expect(button(cart, 'One more Chicken Noodles')).toBeDisabled()
  await expect(button(cart, 'One more Plain Rice')).toBeEnabled()
  await expect(button(cart, 'Review order')).toBeDisabled()
  await button(cart, 'Remove Chicken Noodles').click()
  await expect(noodles).toHaveCount(0)
  await expect(button(cart, 'Review order')).toBeEnabled()

  await changeProfile(page, user, { diet: 'veg' })
  await page.reload()
  cart = await openCart(page)
  await expect(cart).toContainText('Prawn Fry does not suit your veg diet')
  await button(cart, 'Remove Prawn Fry').click()
  await expect(button(cart, 'Review order')).toBeEnabled()

  await changeProfile(page, user, { diet: null })
  await page.reload()
  cart = await openCart(page)
  await expect(cart.getByRole('link', { name: 'Complete your profile' })).toBeVisible()
  await expect(button(cart, 'One more')).toBeDisabled()
  await button(cart, 'Remove Plain Rice').click()
  await expect(cart).toContainText('Your cart is empty')
})

test('a restaurant that has closed', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 2 })
  await page.route('**/api/cart', async (route) => {
    const response = await route.fetch()
    const body = (await response.json()) as { items: unknown[]; restaurant: object }
    if (body.items.length) {
      Object.assign(body.restaurant, { is_open: false })
      const problem = { code: 'restaurant_closed', message: 'R901 is closed', dish_id: null }
      Object.assign(body, { problems: [problem] })
    }
    await route.fulfill({ response, json: body })
  })
  await page.reload()
  const cart = await openCart(page)
  await expect(cart.getByText('Closed now')).toBeVisible()
  await expect(cart).toContainText('Spice Corner is closed. Clear the cart')
  await expect(button(cart, 'One less')).toBeDisabled()
  await expect(button(cart, 'Review order')).toBeDisabled()
  await button(cart, 'Remove Plain Rice').click()
  await expect(cart).toContainText('Your cart is empty')
})

test('a lost answer shows what the cart really is', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 1 })
  const cart = await openCart(page)
  await page.route('**/api/cart/items/*', async (route) => {
    await route.fetch() // The change arrives, but not its answer.
    await route.abort()
  })
  await button(cart, 'One more').click()
  await expect(cart.getByRole('alert')).toContainText('cannot be reached')
  await expect(cart.locator('output')).toHaveText('2')
  await expect(cart.locator('.total')).toContainText('₹200')
  await page.unroute('**/api/cart/items/*')

  await page.route('**/api/cart*', (route) => route.abort())
  await page.route('**/api/cart/**', (route) => route.abort())
  await button(cart, 'One more').click()
  await expect(cart.getByText('This cart may be out of date.')).toBeVisible()
  await expect(button(cart, 'Review order')).toBeDisabled()
  await page.unrouteAll()
  await button(cart, 'Try again').click()
  await expect(cart.getByRole('alert')).toHaveCount(0)
  await expect(button(cart, 'Review order')).toBeEnabled()
})

test('a changed cart makes the order preview old, also after a reload', async ({ page }) => {
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 1 })
  const place = page.getByRole('button', { name: /place order/i })
  let cart = await openCart(page)
  await button(cart, 'Review order').click()
  await expect(place).toBeEnabled()

  cart = await openCart(page)
  await button(cart, 'One more').click()
  await expect(cart.locator('.total')).toContainText('₹200')
  if (isCovering(page)) await button(cart, 'Close').click()
  await expect(place).toHaveCount(0)

  await page.reload()
  await expect(page.getByRole('button', { name: 'Review again' })).toBeVisible()
  await expect(place).toHaveCount(0)
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(place).toContainText('₹200')
})

for (const [width, height] of [
  [320, 568],
  [390, 844],
  [820, 1180],
  [844, 390],
  [1024, 768],
  [1440, 900],
] as const) {
  test(`fits and is accessible at ${width} × ${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const user = await signedIn(page, { budget: 5000 })
    const all = ['D9001', 'D9002', 'D9003', 'D9004', 'D9005', 'D9006', 'D9007']
    await fill(page, user, Object.fromEntries(all.map((dish) => [dish, 1])))
    await changeProfile(page, user, { allergens: ['soy'], budget: 500 })
    await page.reload()

    let cart = page.getByRole('complementary', { name: 'Cart' })
    const bar = page.locator('.cart-bar')
    if (isCovering(page)) {
      await expect(cart).toBeHidden()
      const composer = (await page.getByLabel('Message to Genie').boundingBox())!
      expect((await bar.boundingBox())!.y).toBeLessThan(composer.y)
      await bar.click()
      cart = page.getByRole('dialog', { name: 'Your cart' })
      await expect(cart.getByRole('heading', { name: 'Your cart' })).toBeFocused()
      // The focus stays inside, apart from the browser's own controls.
      for (let i = 0; i < 6; i += 1) {
        await page.keyboard.press('Shift+Tab')
        const outside = page.locator(':is(.top-bar, .chat):focus-within')
        await expect(outside).toHaveCount(0)
      }
    } else {
      await expect(bar).toBeHidden()
      const panel = (await cart.boundingBox())!.width
      expect(panel).toBeGreaterThanOrEqual(340)
      expect(panel).toBeLessThanOrEqual(380)
    }
    // Wait for the sheet to arrive.
    await cart.evaluate((one) => Promise.all(one.getAnimations().map((a) => a.finished)))
    if (height > 480) {
      // Always visible, although the dishes are longer than the screen.
      await expect(button(cart, 'Review order')).toBeInViewport({ ratio: 1 })
    }
    await button(cart, 'Remove Cashew 100% Bowl').scrollIntoViewIfNeeded()
    await expect(button(cart, 'Remove Cashew 100% Bowl')).toBeInViewport({ ratio: 1 })
    if (height > 480) await expect(button(cart, 'Review order')).toBeInViewport({ ratio: 1 })
    await check(page)
    const small = await cart.getByRole('button').evaluateAll((all) =>
      all.filter((one) => one.getBoundingClientRect().height < 44).map((one) => one.outerHTML),
    )
    expect(small, 'every button is at least 44 pixels high').toEqual([])

    await button(cart, 'Clear cart').click()
    await check(page)
    await page.getByRole('button', { name: 'Yes, clear cart' }).click()
    await expect(cart).toContainText('Your cart is empty')
    await check(page)
    if (isCovering(page)) {
      await page.keyboard.press('Escape')
      await expect(cart).toBeHidden()
      await expect(bar).toBeHidden()
      await expect(page.locator('#main')).toBeFocused()
    }
  })
}

test('closing the cart returns to the button that opened it', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const user = await signedIn(page)
  await fill(page, user, { [RICE]: 1 })
  const bar = page.locator('.cart-bar')
  const cart = page.getByRole('dialog', { name: 'Your cart' })
  for (const close of [
    () => page.keyboard.press('Escape'),
    () => button(cart, 'Close cart').click(),
    () => page.mouse.click(195, 40), // The area outside of it.
  ]) {
    await bar.click()
    await expect(cart).toBeVisible()
    await close()
    await expect(cart).toBeHidden()
    await expect(bar).toBeFocused()
  }
})

async function check(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
  const wide = await page.evaluate(() =>
    [document.documentElement, ...document.querySelectorAll('.cart, .cart-body')].map(
      (one) => one.scrollWidth - one.clientWidth,
    ),
  )
  expect(Math.max(...wide), 'nothing is wider than its place').toBeLessThanOrEqual(0)
}
