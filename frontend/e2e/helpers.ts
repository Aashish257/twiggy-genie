import { expect } from '@playwright/test'
import type { APIRequestContext, Locator, Page } from '@playwright/test'

export const PASSWORD = 'a long test password'

export interface User {
  token: string
  api: {
    get: (path: string) => Promise<{ total: unknown; items: unknown }>
    post: (path: string, data?: object) => Promise<unknown>
  }
}

/** A user in Pune with a complete profile, whose session is already open in the page. */
export async function signedIn(
  page: Page,
  profile: { allergens?: string[]; budget?: number } = {},
): Promise<User> {
  const response = await page.request.post('/api/eval/token', {
    data: { diet: 'nonveg', allergens: [], city: 'Pune', ...profile },
  })
  const { token } = (await response.json()) as { token: string }
  await page.goto('/login')
  await page.evaluate((token) => {
    const session = { token, email: 'user@example.com', expiresAt: Date.now() + 3_600_000 }
    sessionStorage.setItem('twiggy.session', JSON.stringify(session))
    sessionStorage.setItem('twiggy.email', session.email)
  }, token)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: "What's cooking today?" })).toBeVisible()
  return { token, api: apiFor(page.request, token) }
}

function apiFor(request: APIRequestContext, token: string): User['api'] {
  const headers = { Authorization: `Bearer ${token}` }
  return {
    get: async (path) => (await request.get(`/api${path}`, { headers })).json(),
    post: async (path, data = {}) => (await request.post(`/api${path}`, { headers, data })).json(),
  }
}

export async function say(page: Page, text: string): Promise<void> {
  await page.getByLabel('Message to Genie').fill(text)
  await page.keyboard.press('Enter')
}

export const isMobile = (page: Page) => page.viewportSize()!.width < 640

/** The cart beside the chat, or on a phone the sheet that opens over it. */
export async function openCart(page: Page): Promise<Locator> {
  if (!isMobile(page)) return page.getByRole('complementary', { name: 'Cart' })
  // Not the button that a message from Genie can have.
  await page.locator('.cart-bar').click()
  return page.getByRole('dialog', { name: 'Your cart' })
}

export async function review(page: Page): Promise<void> {
  await (await openCart(page)).getByRole('button', { name: 'Review order' }).click()
}

export async function orderCount(user: User): Promise<number> {
  return Number((await user.api.get('/orders')).total)
}
