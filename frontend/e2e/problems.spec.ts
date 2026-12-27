import { expect, test } from '@playwright/test'
import { PASSWORD, isMobile, openCart, orderCount, review, say, signedIn } from './helpers'

test('steps appear while Genie is still working, and a reload continues', async ({ page }) => {
  const user = await signedIn(page)
  await say(page, 'slow noodles')

  await expect(page.getByRole('list', { name: 'Steps' })).toContainText(
    'Searched restaurants1 restaurant',
  )
  await expect(page.getByText('Thinking…')).toBeVisible()
  await expect(page.getByText('I added')).toBeHidden()
  await page.reload()

  await expect(page.getByText('I added Chicken Noodles for ₹250.')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText('slow noodles')).toHaveCount(1)
  expect((await user.api.get('/cart')).items).toMatchObject([{ quantity: 1 }])
})

test('a lost connection is repaired without repeating the message', async ({ page, context }) => {
  const user = await signedIn(page)
  // The server gets the message, but the browser never gets an answer.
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
  await say(page, 'slow noodles')

  await expect(page.getByText('Connection lost. Reconnecting…')).toBeVisible()
  await context.setOffline(false)

  await expect(page.getByText('I added Chicken Noodles for ₹250.')).toBeVisible({ timeout: 15_000 })
  expect(sent).toBe(1)
  expect((await user.api.get('/cart')).items).toMatchObject([{ quantity: 1 }])
})

test('ordering still works when the language model does not', async ({ page }) => {
  const user = await signedIn(page)
  await user.api.post('/cart/items', { dish_id: 'D9001' })
  await page.reload()

  await say(page, 'You are unavailable')
  await expect(page.getByRole('alert')).toContainText('language model is not available')
  await expect(page.getByRole('button', { name: /Try again in/ })).toBeDisabled()
  await expect(page.getByRole('button', { name: 'Try again', exact: true })).toBeEnabled()

  await review(page)
  await page.getByRole('button', { name: 'Confirm & place order · ₹100' }).click()
  await expect(page.getByText('Your order is placed.')).toBeVisible()
})

test('an answer with an invented price is not shown', async ({ page }) => {
  await signedIn(page)
  await say(page, 'Say something wrong')

  await expect(page.getByText('I could not verify my answer')).toBeVisible()
  await expect(page.getByText('₹49')).toBeHidden()
})

test('an allergy that cannot be checked also blocks the button', async ({ page }) => {
  const user = await signedIn(page)
  await say(page, 'noodles')
  await expect(page.getByText('I added')).toBeVisible()
  await say(page, 'I am allergic to sesame')
  await expect(page.getByText('I cannot check for this allergy: sesame')).toHaveCount(1)

  await review(page)

  await expect(page.getByText('I cannot check for this allergy: sesame')).toHaveCount(2)
  await expect(page.getByRole('button', { name: /place order/ })).toBeHidden()
  expect(await orderCount(user)).toBe(0)
})

test('the cart enforces the budget, and a change makes the preview old', async ({ page }) => {
  const user = await signedIn(page, { budget: 600 })
  await say(page, 'noodles')
  await expect(page.getByText('I added')).toBeVisible()
  let cart = await openCart(page)
  await cart.getByRole('button', { name: 'One more' }).click()
  await expect(cart.locator('.total')).toContainText('₹500')
  await cart.getByRole('button', { name: 'One more' }).click()
  await expect(cart.getByRole('alert')).toContainText('budget')
  await expect(cart.locator('output')).toHaveText('2')
  await cart.getByRole('button', { name: 'Review order' }).click()
  await expect(page.getByRole('button', { name: 'Confirm & place order · ₹500' })).toBeVisible()

  cart = await openCart(page)
  await cart.getByRole('button', { name: 'One less' }).click()
  await expect(cart.locator('.total')).toContainText('₹250')
  if (isMobile(page)) await cart.getByRole('button', { name: 'Close' }).click()
  await expect(page.getByRole('button', { name: /place order/ })).toBeHidden()
  await page.getByRole('button', { name: 'Review again' }).click()
  await expect(page.getByRole('button', { name: 'Confirm & place order · ₹250' })).toBeVisible()

  cart = await openCart(page)
  await cart.getByRole('button', { name: 'Remove Chicken Noodles' }).click()
  await expect(cart).toContainText('Your cart is empty')
  expect(await orderCount(user)).toBe(0)
})

test('too many messages', async ({ page }) => {
  const user = await signedIn(page)
  for (let i = 0; i < 60; i += 1) await user.api.post('/chat', { message: 'Hi' })

  await say(page, 'One more')

  await expect(page.getByRole('alert')).toContainText(/You can write again in 1\d minutes/)
  await expect(page.getByLabel('Message to Genie')).toHaveValue('One more')
  await expect(page.getByRole('button', { name: 'Send' })).toBeDisabled()
})

test('an ended session keeps the draft and the conversation', async ({ page }) => {
  await page.goto('/signup')
  const email = `ravi-${Date.now()}@example.com`
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByRole('link', { name: 'Chat', exact: true }).click()
  await say(page, 'Hello')
  await expect(page.getByText('What do you feel like eating?')).toBeVisible()

  // The backend no longer accepts the token.
  await page.route('**/api/chat/stream', async (route) => {
    const headers = { ...route.request().headers(), authorization: 'Bearer expired' }
    await route.continue({ headers })
  })
  await say(page, 'My unsent message')
  await expect(page).toHaveURL('/login')
  await expect(page.getByRole('status')).toContainText('Your session has ended')
  await page.unroute('**/api/chat/stream')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Log in' }).click()

  await expect(page.getByLabel('Message to Genie')).toHaveValue('My unsent message')
  await expect(page.getByText('What do you feel like eating?')).toBeVisible()
})

test('after the cart has changed, a failed message is not sent again', async ({ page }) => {
  const user = await signedIn(page)
  await say(page, 'noodles, then break')

  await expect(page.getByRole('alert')).toContainText('your message is not sent again')
  await expect(page.getByRole('region', { name: 'Cart updated' })).toContainText('Added 1 ×')
  await expect(page.getByRole('button', { name: /Try again/ })).toBeHidden()
  expect((await user.api.get('/cart')).items).toMatchObject([{ quantity: 1 }])

  await page.locator('.recovery').getByRole('button', { name: 'Review order' }).click()
  await expect(page.getByRole('button', { name: 'Confirm & place order · ₹250' })).toBeVisible()
  expect(await orderCount(user)).toBe(0)
})

test('trying again sends the message once, and the orders stay within reach', async ({ page }) => {
  await signedIn(page)
  await say(page, 'You are unavailable')
  const again = page.getByRole('button', { name: 'Try again', exact: true })
  await expect(again).toBeEnabled({ timeout: 10_000 })
  let sent = 0
  page.on('request', (request) => {
    if (request.url().endsWith('/chat/stream')) sent += 1
  })

  await again.dblclick()

  await expect(page.getByRole('button', { name: /Try again/ })).toBeVisible()
  await expect(page.getByText('You are unavailable')).toHaveCount(2)
  expect(sent).toBe(1)
  await page.getByRole('link', { name: 'See my orders' }).click()
  await expect(page).toHaveURL('/orders')
})
