import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { PASSWORD } from './helpers'

const newEmail = () => `meera-${Date.now()}@example.com`
const password = (page: Page) => page.getByLabel('Password', { exact: true })

async function fill(page: Page, email: string, secret: string): Promise<void> {
  await page.getByLabel('Email').fill(email)
  await password(page).fill(secret)
}

test('signing up explains mistakes, and then opens the profile', async ({ page }) => {
  await page.goto('/signup')
  const button = page.getByRole('button', { name: 'Create account' })

  await button.click()
  await expect(page.getByText('Enter your email address')).toBeVisible()
  await expect(page.getByText('Choose a password')).toBeVisible()
  await expect(page.getByLabel('Email')).toBeFocused()

  await fill(page, 'meera@', 'short')
  await button.click()
  await expect(page.getByText('Enter a full email address')).toBeVisible()
  await expect(page.getByText('Use at least 12 characters')).toBeVisible()
  await expect(password(page)).toHaveAccessibleDescription('Use at least 12 characters')

  // The browser accepts this address, but the backend does not.
  await fill(page, 'meera@localhost', PASSWORD)
  await expect(page.locator('.hint-met')).toHaveText('At least 12 characters')
  await button.click()
  await expect(page.locator('.field-error')).toBeVisible()
  await expect(page.locator('.field-error')).not.toContainText(PASSWORD)
  await expect(page.getByLabel('Email')).toBeFocused()

  const email = newEmail()
  await page.getByLabel('Email').fill(email)
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL('/profile')

  await page.getByRole('button', { name: 'Log out' }).click()
  await page.getByRole('link', { name: 'Create an account' }).click()
  // The login page has the same fields.
  await expect(page).toHaveURL('/signup')
  await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible()
  await fill(page, email, PASSWORD)
  await button.click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page).toHaveURL('/signup')
})

test('only the keyboard, and showing the password', async ({ page }) => {
  await page.goto('/login')
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Email')).toBeFocused()
  await page.keyboard.type('meera@example.com')
  await page.keyboard.press('Tab')
  await page.keyboard.type('a secret')
  await page.keyboard.press('Tab')
  const toggle = page.getByRole('button', { name: 'Show password' })
  await expect(toggle).toBeFocused()
  await expect(password(page)).toHaveAttribute('type', 'password')

  await page.keyboard.press('Space')
  await expect(password(page)).toHaveAttribute('type', 'text')
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await page.keyboard.press('Space')
  await expect(password(page)).toHaveAttribute('type', 'password')
  await expect(password(page)).toHaveValue('a secret')

  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Log in' })).toBeFocused()
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL('/signup')
})

test('waiting for the server, and a lost connection', async ({ page }) => {
  let sent = 0
  let answer = () => {}
  await page.route('**/api/auth/login', async (route) => {
    sent += 1
    await new Promise<void>((resolve) => (answer = resolve))
    await route.abort('connectionreset')
  })
  await page.goto('/login')
  await fill(page, 'meera@example.com', PASSWORD)
  await page.getByRole('button', { name: 'Show password' }).click()
  await page.getByRole('button', { name: 'Log in' }).dblclick()

  const button = page.getByRole('button', { name: 'Logging in…' })
  await expect(button).toBeDisabled()
  await expect(button).toHaveAttribute('aria-busy', 'true')
  await expect(password(page)).toHaveAttribute('type', 'password')
  expect(sent).toBe(1)

  answer()
  await expect(page.getByRole('alert')).toContainText('cannot be reached')
  await expect(page.getByRole('button', { name: 'Log in' })).toBeEnabled()
})

test('wrong passwords, until there were too many', async ({ page }) => {
  await page.goto('/login')
  const email = newEmail()
  const button = page.getByRole('button', { name: 'Log in' })
  for (let i = 0; i < 5; i += 1) {
    await fill(page, email, `wrong password ${i}`)
    await button.click()
    await expect(page.getByRole('alert')).toHaveText('Incorrect email or password')
    await expect(password(page)).toBeFocused()
  }

  await button.click()

  await expect(page.getByRole('alert')).toHaveText('Too many attempts. Please wait.')
  await expect(page.getByRole('button', { name: /^Try again in 1\d minutes$/ })).toBeDisabled()
})

for (const [width, height] of [
  [320, 480],
  [360, 640],
  [390, 844],
  [768, 1024],
  [844, 390],
  [1024, 768],
  [1440, 900],
]) {
  test(`the layout at ${width} × ${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    for (const path of ['/login', '/signup']) {
      await page.goto(path)
      await page.getByRole('button', { name: /^(Log in|Create account)$/ }).click()
      await expect(page.locator('.field-error')).toHaveCount(2) // The tallest state.
      await page.evaluate(() => document.fonts.ready)

      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
      const problems = await page.evaluate(() => {
        const found: string[] = []
        const root = document.documentElement
        if (root.scrollWidth > root.clientWidth) found.push('the page is too wide')
        for (const element of document.querySelectorAll('.auth *')) {
          const box = element.getBoundingClientRect()
          if (box.width === 0) continue
          const name = `${element.tagName}.${element.getAttribute('class') ?? ''}`
          if (box.left < 0 || box.right > root.clientWidth) found.push(`${name} is cut off`)
          if (element.matches('button, input, .auth-switch a') && box.height < 44) {
            found.push(`${name} is too small to touch`)
          }
        }
        return found
      })
      expect(problems).toEqual([])

      // Everything can be reached by scrolling, and nothing covers it.
      for (const target of ['Email', 'Password']) {
        await page.getByLabel(target, { exact: true }).click({ trial: true })
      }
      await page.locator('.auth-switch a').click({ trial: true })

      const brand = (await page.locator('.auth-brand').boundingBox())!
      const form = (await page.locator('.auth-form').boundingBox())!
      expect(form.width).toBeLessThanOrEqual(420)
      if (width >= 1024) expect(brand.width).toBe(width / 2)
      if (width >= 768) expect(form.x).toBeGreaterThan(brand.width)
      else expect(form.y).toBeGreaterThan(brand.y + brand.height)
    }
  })
}
