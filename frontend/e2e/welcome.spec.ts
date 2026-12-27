import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { PASSWORD, isMobile, signedIn } from './helpers'

test('a suggestion is sent as a normal message, and the profile stays the same', async ({
  page,
}) => {
  const user = await signedIn(page, { allergens: ['peanut'], budget: 600 })
  await expect(page.getByRole('definition')).toHaveText(['Pune', 'Non-vegetarian', '₹600 per order'])
  const before = await user.api.get('/profile')

  const sent = page.waitForRequest('**/api/chat/stream')
  await page.getByRole('button', { name: /Quick delivery/ }).click()

  const body = (await sent).postDataJSON() as object
  expect(body).toMatchObject({ message: 'What can arrive in 30 minutes?' })
  expect(Object.keys(body).sort()).toEqual(['conversation_id', 'message', 'message_id'])
  await expect(page.getByText('What do you feel like eating?')).toBeVisible()
  await expect(page.getByRole('heading', { name: "What's cooking today?" })).toBeHidden()
  expect(await user.api.get('/profile')).toEqual(before)

  await page.getByRole('button', { name: 'New conversation' }).click()
  await expect(page.getByRole('heading', { name: "What's cooking today?" })).toBeInViewport()
})

test('a new user is asked to complete the profile', async ({ page }) => {
  await page.goto('/signup')
  await page.getByLabel('Email').fill(`nila-${Date.now()}@example.com`)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByRole('link', { name: 'Chat', exact: true }).click()

  await expect(page.getByText('I still need your diet, allergies')).toBeVisible()
  await expect(page.getByRole('definition')).toHaveCount(0)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.getByRole('link', { name: 'Complete your profile' }).click()
  await expect(page).toHaveURL('/profile')
})

test('Shift and Enter start a new line, and Enter sends both', async ({ page }) => {
  await signedIn(page)
  const input = page.getByLabel('Message to Genie')
  const height = async () => (await input.boundingBox())!.height
  const oneLine = await height()

  await input.fill('Hello')
  await page.keyboard.press('Shift+Enter')
  await page.keyboard.type('Genie')
  await expect(input).toHaveValue('Hello\nGenie')
  expect(await height()).toBeGreaterThan(oneLine)

  await page.keyboard.press('Enter')
  await expect(input).toHaveValue('')
  await expect(page.locator('.message-user')).toContainText('Hello\nGenie')
})

test('the welcome sits in the middle, and starts at its top when it is too long', async ({
  page,
}) => {
  await signedIn(page)
  await expect(page.getByRole('definition').first()).toBeVisible()
  const space = await page.evaluate(() => {
    const outer = document.querySelector('.chat-scroll')!.getBoundingClientRect()
    const inner = document.querySelector('.welcome')!.getBoundingClientRect()
    return { above: inner.top - outer.top, below: outer.bottom - inner.bottom }
  })
  expect(Math.abs(space.above - space.below)).toBeLessThan(24)
  await expect(page.getByRole('complementary', { name: 'Cart' })).toBeVisible({
    visible: !isMobile(page),
  })

  await page.setViewportSize({ width: 320, height: 480 })
  await page.reload()
  await expect(page.getByRole('definition').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: "What's cooking today?" })).toBeInViewport()
  expect(await page.locator('.chat-scroll').evaluate((element) => element.scrollTop)).toBe(0)
})
