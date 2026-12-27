import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { isMobile, openCart, review, say, signedIn } from './helpers'

async function check(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow, 'nothing is wider than the screen').toBeLessThanOrEqual(0)
  const below = await page.evaluate(() => {
    const { scrollHeight, clientHeight } = document.documentElement
    return document.querySelector('.app') ? scrollHeight - clientHeight : 0
  })
  expect(below, 'only the content scrolls, not the whole page').toBeLessThanOrEqual(0)
}

test('every page is accessible and fits the screen', async ({ page }) => {
  for (const path of ['/login', '/signup']) {
    await page.goto(path)
    await check(page)
  }
  await signedIn(page)
  await check(page)
  await say(page, 'A feast')
  await expect(page.getByText('I added')).toBeVisible()
  await openCart(page)
  await check(page)
  if (isMobile(page)) await page.getByRole('button', { name: 'Close' }).click()
  await review(page)
  await expect(page.getByRole('region', { name: 'Review your order' })).toBeVisible()
  await check(page)
  await page.getByRole('button', { name: 'Continue to final approval' }).click()
  const final = page.getByRole('button', { name: /^Place order/ })
  await expect(final).toBeEnabled()
  await check(page)
  await final.click()
  await page.getByRole('link', { name: 'Track your order' }).click()
  await page.getByRole('button', { name: 'Cancel order' }).click()
  await check(page)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  await check(page)
  await page.goto('/profile')
  await expect(page.getByRole('button', { name: 'Save preferences' })).toBeVisible()
  await check(page)
})

test('a very small screen', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 })
  await signedIn(page)
  await say(page, 'A feast')
  await expect(page.getByText('I added')).toBeVisible()
  await review(page)
  await expect(page.getByRole('region', { name: 'Review your order' })).toBeVisible()
  await check(page)
  // A conversation that is much longer than the screen.
  await page.getByRole('button', { name: 'Continue to final approval' }).click()
  const final = page.getByRole('button', { name: /^Place order/ })
  await expect(final).toBeEnabled()
  await check(page)
  await final.click()
  await expect(page.getByText('Your order is placed.')).toBeVisible()
  await check(page)
})
