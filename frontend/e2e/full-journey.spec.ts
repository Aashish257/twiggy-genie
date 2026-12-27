import { expect, test } from '@playwright/test'
import type { APIRequestContext } from '@playwright/test'
import { PASSWORD, isMobile, openCart, review, say } from './helpers'

interface OrderPage {
  total: number
  orders: { id: string; total: string; status: string }[]
}

/** What the server knows about the user, whatever the page shows. */
function serverOf(request: APIRequestContext, token: string) {
  const headers = { Authorization: `Bearer ${token}` }
  return {
    orders: async () =>
      (await (await request.get('/api/orders', { headers })).json()) as OrderPage,
    cart: async () =>
      (await (await request.get('/api/cart', { headers })).json()) as { total: string },
    say: (message: string) => request.post('/api/chat', { headers, data: { message } }),
  }
}

test('everything a user does, with one account', async ({ page, context }) => {
  test.setTimeout(150_000)
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation({ latitude: 18.5204, longitude: 73.8567 })
  const email = `meera-${Date.now()}@example.com`
  const token = () =>
    page.evaluate(
      () => (JSON.parse(sessionStorage.getItem('twiggy.session')!) as { token: string }).token,
    )
  async function logIn() {
    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
    await page.getByRole('button', { name: 'Log in' }).click()
  }
  const chat = () => page.getByRole('link', { name: 'Chat', exact: true }).click()
  const card = page.getByRole('region', { name: 'Order placed' })

  await test.step('register and complete the profile', async () => {
    await page.goto('/signup')
    await page.getByLabel('Email').fill(email)
    await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
    await page.getByRole('button', { name: 'Create account' }).click()
    await expect(page).toHaveURL('/profile')
    await page.getByLabel('Non-vegetarian').check()
    await page.getByLabel('Peanut').check()
    await page.getByLabel('Address').fill('12 Test Road')
    await page.getByLabel('City').selectOption('Pune')
    await page.getByRole('button', { name: 'Use current location' }).click()
    await expect(page.getByLabel('Latitude')).toHaveValue('18.52040')
    await page.getByRole('button', { name: 'Save preferences' }).click()
    await expect(page.getByText('Preferences saved')).toBeVisible()
  })

  await test.step('log out and in again, and find the profile saved', async () => {
    await page.getByRole('button', { name: 'Log out' }).click()
    await expect(page).toHaveURL('/login')
    await page.goto('/profile')
    await expect(page).toHaveURL('/login')
    await logIn()
    await expect(page.getByLabel('Address')).toHaveValue('12 Test Road')
    await expect(page.getByLabel('Peanut')).toBeChecked()
    await chat()
  })
  const server = serverOf(page.request, await token())

  await test.step('search, and see the real steps while they arrive', async () => {
    await say(page, 'slow, find noodles')
    await expect(page.getByRole('list', { name: 'Steps' })).toContainText('Searched restaurants')
    await expect(page.getByText('Thinking…')).toBeVisible()
    await expect(page.getByText('I found Chicken Noodles for ₹250.')).toBeVisible()
  })

  await test.step('add the dish and change its quantity', async () => {
    await page.getByRole('button', { name: 'Add to cart: Chicken Noodles' }).click()
    const cart = await openCart(page)
    await cart.getByRole('button', { name: 'One more Chicken Noodles' }).click()
    await expect(cart.locator('.total')).toContainText('₹500')
    expect((await server.cart()).total).toBe('500.00')
    if (isMobile(page)) await cart.getByRole('button', { name: 'Close' }).click()
  })

  await test.step('declining the review changes nothing', async () => {
    await review(page)
    await page.getByRole('button', { name: 'Not now' }).click()
    await expect(page.getByRole('button', { name: /place order/ })).toBeHidden()
    expect((await server.cart()).total).toBe('500.00')
    expect((await server.orders()).total).toBe(0)
  })

  await test.step('one approval, clicked twice, places one order', async () => {
    await review(page)
    await page.getByRole('button', { name: 'Confirm & place order · ₹500' }).dblclick()
    await expect(card).toContainText('₹500')
    expect(await server.orders()).toMatchObject({ total: 1, orders: [{ total: '500.00' }] })
    expect((await server.cart()).total).toBe('0.00')
  })

  await test.step('above ₹2,000, the first approval places nothing', async () => {
    await say(page, 'a feast')
    await expect(page.getByText('The total is ₹2250.00.')).toBeVisible()
    await review(page)
    await page.getByRole('button', { name: 'Continue to final approval' }).dblclick()
    const final = page.getByRole('button', { name: 'Place order · ₹2,250' })
    await expect(final).toBeEnabled()
    expect((await server.orders()).total).toBe(1)
    await final.dblclick()
    await expect(card).toHaveCount(2)
    expect((await server.orders()).total).toBe(2)
  })

  await test.step('track the order, cancel it, and find it cancelled after a reload', async () => {
    await card.last().getByRole('link', { name: 'Track your order' }).click()
    const order = page.getByRole('article').filter({ hasText: '₹2,250' })
    await expect(order.locator('[aria-current=step]')).toBeVisible()
    await order.getByRole('button', { name: 'Cancel order' }).click()
    await page.getByRole('button', { name: 'Yes, cancel order' }).click()
    await expect(page.locator('.orders-result')).toContainText('is cancelled')
    await page.reload()
    await expect(order).toContainText('Nothing will be delivered')
    const { orders } = await server.orders()
    expect(orders.filter(({ status }) => status === 'cancelled')).toHaveLength(1)
  })

  await test.step('the model fails, and trying again repeats no order', async () => {
    await chat()
    await say(page, 'You are unavailable')
    const again = page.getByRole('button', { name: 'Try again', exact: true })
    await expect(again).toBeEnabled({ timeout: 10_000 })
    await again.click()
    await expect(page.getByText('You are unavailable')).toHaveCount(2)
    await expect(page.getByRole('alert')).toContainText('language model is not available')
    expect((await server.orders()).total).toBe(2)
  })

  await test.step('after an expired session, the unsent message is still there', async () => {
    await page.route('**/api/chat/stream', async (route) => {
      const headers = { ...route.request().headers(), authorization: 'Bearer expired' }
      await route.continue({ headers })
    })
    await say(page, 'My unsent message')
    await expect(page).toHaveURL('/login')
    await expect(page.getByRole('status')).toContainText('Your session has ended')
    await page.unroute('**/api/chat/stream')
    await logIn()
    await expect(page.getByLabel('Message to Genie')).toHaveValue('My unsent message')
    await expect(card).toHaveCount(2)
  })

  await test.step('too many messages', async () => {
    for (let status = 200, i = 0; status !== 429 && i < 61; i += 1) {
      status = (await server.say('Hi')).status()
    }
    await page.getByRole('button', { name: 'Send' }).click()
    await expect(page.getByRole('alert')).toContainText('You can write again in')
  })

  await test.step('log out, and every page is closed', async () => {
    await page.getByRole('button', { name: 'Log out' }).click()
    for (const path of ['/', '/orders', '/profile']) {
      await page.goto(path)
      await expect(page).toHaveURL('/login')
    }
  })
})
