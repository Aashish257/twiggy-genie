import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { isMobile, openCart, say, signedIn } from './helpers'

const lastAnswer = (page: Page) => page.locator('.message-assistant').last()
const dishes = (page: Page) => lastAnswer(page).locator('.dish')

async function expectGoodPage(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([])
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
  const wide = await page.evaluate(() =>
    [...document.querySelectorAll('.messages *:not(.visually-hidden)')]
      .filter((element) => element.scrollWidth > element.clientWidth + 1 && element.clientWidth > 0)
      .map((element) => element.className),
  )
  expect(wide).toEqual([])
}

test('finding a dish adds nothing until the user adds it', async ({ page }) => {
  const user = await signedIn(page)
  await say(page, 'Find noodles')

  const card = dishes(page)
  await expect(card).toHaveCount(1)
  for (const text of ['Chicken Noodles', 'Spice Corner', '₹250', 'Non-vegetarian', '4.5', 'Mild']) {
    await expect(card).toContainText(text)
  }
  await expect(card).toContainText('About 25 min')
  expect((await user.api.get('/cart')).items).toEqual([])

  await card.getByRole('button', { name: 'Add to cart: Chicken Noodles' }).click()

  await expect(card).toContainText('1 in cart')
  expect((await user.api.get('/cart')).total).toBe('250.00')
  await expect(card.getByRole('button', { name: /^View cart/ })).toBeVisible({ visible: isMobile(page) })
  if (isMobile(page)) await card.getByRole('button', { name: /View/ }).click()
  const cart = isMobile(page)
    ? page.getByRole('dialog', { name: 'Your cart' })
    : page.getByRole('complementary', { name: 'Cart' })
  await cart.getByRole('button', { name: 'One more Chicken Noodles' }).click()
  await expect(cart.getByText('₹500').first()).toBeVisible()
  await expect(card).toContainText('2 in cart')
})

test('several dishes, untrusted markup and a reload', async ({ page }) => {
  await signedIn(page)
  await say(page, 'Recommend something')

  await expect(dishes(page)).toHaveCount(2)
  await expect(dishes(page).first()).toContainText('Chilli Paneer')
  const answer = lastAnswer(page).locator('.markdown')
  await expect(answer.locator('li')).toHaveCount(2)
  await expect(answer.locator('strong').first()).toHaveText('two ideas')
  await expect(answer).toContainText('<img src=x')
  await expect(answer.locator('img, a')).toHaveCount(0)
  await expect(page).not.toHaveTitle(/hacked/)

  await lastAnswer(page).getByRole('button', { name: 'Show 5 more dishes' }).click()
  await expect(dishes(page)).toHaveCount(7)
  await expectGoodPage(page)

  await page.reload()
  await expect(dishes(page)).toHaveCount(2)
  await expect(dishes(page).first().getByRole('button', { name: /^Add/ })).toBeVisible()
})

test('ten dishes for ₹2,500 are never described as one', async ({ page }) => {
  await signedIn(page)
  await say(page, 'I would like noodles')
  const update = lastAnswer(page).getByRole('region', { name: 'Cart updated' })
  await expect(update).toContainText('Added 1 × Chicken Noodles')

  await say(page, 'A feast')

  await expect(update).toContainText('Added 9 × Chicken Noodles')
  await expect(update).toContainText('10 ×')
  await expect(update.locator('.total')).toContainText('₹2,500')
  await expect(page.getByText('Your cart has changed since this answer.')).toHaveCount(1)
  const cart = await openCart(page)
  await expect(cart.getByText('10 items').first()).toBeVisible()
  await expect(cart.locator('.total')).toContainText('₹2,500')
})

test('refusals and an empty search are clear', async ({ page }) => {
  const user = await signedIn(page, { budget: 300, allergens: ['peanut'] })
  await say(page, 'A feast')
  const refusal = lastAnswer(page).getByRole('region', { name: 'Above your budget' })
  await expect(refusal).toContainText('₹2250.00 is over your budget of ₹300.00')
  expect((await user.api.get('/cart')).items).toEqual([])

  await say(page, 'Any sushi?')
  await expect(lastAnswer(page).getByRole('region', { name: 'No matching dishes' })).toContainText(
    'no peanut',
  )

  await say(page, 'I am allergic to sesame. Find noodles')
  await expect(
    lastAnswer(page).getByRole('region', { name: 'Your allergy cannot be checked' }),
  ).toBeVisible()
  await expect(dishes(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Add to cart/ })).toHaveCount(0)
  await expectGoodPage(page)
})

test('a dish from another restaurant is refused on its card', async ({ page }) => {
  const user = await signedIn(page)
  await user.api.post('/cart/items', { dish_id: 'D9011' })
  await page.reload()
  await say(page, 'Find noodles')

  await dishes(page).getByRole('button', { name: /^Add/ }).click()

  await expect(dishes(page).getByRole('alert')).toHaveText(
    'Your cart has dishes from Green Leaf, and Chicken Noodles is from Spice Corner. Clear the cart first',
  )
  expect((await user.api.get('/cart')).total).toBe('300.00')
})

for (const width of [320, 768, 1024, 1440]) {
  test(`the layout at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await signedIn(page)
    await say(page, 'Recommend something')
    await expect(dishes(page)).toHaveCount(2)
    await say(page, 'A feast')
    await expect(lastAnswer(page).getByRole('region', { name: 'Cart updated' })).toBeVisible()
    await expectGoodPage(page)
  })
}
