import { expect, test } from '@playwright/test'
import { PASSWORD, isMobile, openCart, say, signedIn } from './helpers'

test('from signing up to a tracked and cancelled order', async ({ page, context }) => {
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation({ latitude: 18.5204, longitude: 73.8567 })

  await page.goto('/orders')
  await expect(page).toHaveURL('/login')
  await page.getByRole('link', { name: 'Create an account' }).click()
  const email = `asha-${Date.now()}@example.com`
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
  await page.getByRole('link', { name: 'Ask Genie' }).click()

  await say(page, 'I would like noodles')
  await expect(page.getByText('I added Chicken Noodles for ₹250.')).toBeVisible()
  await page.getByText('Activity').click()
  const steps = page.getByRole('list', { name: 'Steps' })
  await expect(steps).toContainText('Read the menuSpice Corner, 6 dishes')

  const cart = await openCart(page)
  await expect(cart.getByText('₹250', { exact: true }).last()).toBeVisible()
  await cart.getByRole('button', { name: 'One more Chicken Noodles' }).click()
  await expect(cart.locator('.total')).toContainText('₹500')
  await cart.getByRole('button', { name: 'Review order' }).click()

  const card = page.getByRole('region', { name: 'Check your order' })
  await expect(card).toContainText('Nothing has been ordered yet')
  await expect(card).toContainText('12 Test Road')
  await card.getByRole('button', { name: 'Confirm & place order · ₹500' }).click()
  await expect(page.getByText('Your order is placed.')).toBeVisible()
  if (!isMobile(page)) await expect(cart).toContainText('Your cart is empty')

  await page.getByRole('link', { name: 'Track your order' }).click()
  const order = page.getByRole('article', { name: 'Order from Spice Corner' })
  await expect(order.locator('[aria-current=step]')).toContainText('Placed')
  // The page follows the order without being reloaded.
  await expect(order.locator('[aria-current=step]')).toContainText('Preparing', { timeout: 20_000 })
  await order.getByRole('button', { name: 'Cancel order' }).click()
  await page.getByRole('button', { name: 'Keep order' }).click()
  await expect(order).toContainText('Preparing')
  await order.getByRole('button', { name: 'Cancel order' }).click()
  await page.getByRole('button', { name: 'Yes, cancel order' }).click()
  await expect(page.getByText('Your order from Spice Corner is cancelled.')).toBeVisible()
  await expect(order).toContainText('Nothing will be delivered')

  await page.getByRole('button', { name: 'Log out' }).click()
  await expect(page).toHaveURL('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill('not the password')
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByRole('alert')).toContainText('Incorrect email or password')
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page).toHaveURL('/orders')
})

test('cancelling in the chat needs an approval too', async ({ page }) => {
  const user = await signedIn(page)
  await user.api.post('/cart/items', { dish_id: 'D9001' })
  const preview = (await user.api.post('/orders/preview')) as { confirmation_id: string }
  await user.api.post('/orders', { confirmation_id: preview.confirmation_id })

  await say(page, 'Cancel my order')
  const card = page.getByRole('region', { name: 'Cancel this order?' })
  await page.getByText('Activity').click()
  await expect(page.getByText('Your approval is needed')).toBeVisible()
  await card.getByRole('button', { name: 'Yes, cancel order' }).click()

  await expect(page.getByText('Your order is cancelled.')).toBeVisible()
})
