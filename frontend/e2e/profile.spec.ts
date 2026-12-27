import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const PUNE = { latitude: 18.5204, longitude: 73.8567 }
const COMPLETE = {
  diet: 'veg',
  allergens: ['peanut'],
  delivery_address: '12 Test Road',
  city: 'Pune',
  ...PUNE,
  budget: '450.50',
}

const NEW = {
  diet: null,
  allergens: null,
  delivery_address: null,
  city: null,
  latitude: null,
  longitude: null,
  budget: null,
}

/** A user on the profile page. Without signing up, because an address may do that only rarely. */
async function open(page: Page, profile: object = NEW): Promise<void> {
  const response = await page.request.post('/api/eval/token', {
    data: { diet: 'veg', allergens: [], city: 'Pune' },
  })
  const { token } = (await response.json()) as { token: string }
  await page.goto('/login')
  await page.evaluate((token) => {
    const session = { token, email: 'user@example.com', expiresAt: Date.now() + 3_600_000 }
    sessionStorage.setItem('twiggy.session', JSON.stringify(session))
    sessionStorage.setItem('twiggy.email', session.email)
  }, token)
  const headers = await authorization(page)
  expect((await page.request.patch('/api/profile', { headers, data: profile })).ok()).toBe(true)
  await page.goto('/profile')
  await expect(save(page)).toBeVisible()
}

async function authorization(page: Page) {
  const session = await page.evaluate(() => sessionStorage.getItem('twiggy.session')!)
  return { Authorization: `Bearer ${(JSON.parse(session) as { token: string }).token}` }
}

async function saved(page: Page): Promise<Record<string, unknown>> {
  return (await page.request.get('/api/profile', { headers: await authorization(page) })).json()
}

const save = (page: Page) => page.getByRole('button', { name: 'Save preferences' })
const diet = (page: Page, name: string) => page.getByRole('radio', { name, exact: true })
const allergy = (page: Page, name: string) => page.getByRole('checkbox', { name, exact: true })
const manual = (page: Page) => page.getByText('Enter coordinates yourself')
const locate = (page: Page) => page.getByRole('button', { name: 'Use current location' })

async function saveAndWait(page: Page): Promise<void> {
  await save(page).click()
  await expect(page.getByText('Preferences saved')).toBeVisible()
}

/** Makes the browser answer like a device without a usable position. */
async function failToLocate(page: Page, code: number): Promise<void> {
  await page.addInitScript((code) => {
    navigator.geolocation.getCurrentPosition = (_, onError) =>
      onError!({ code, message: '', PERMISSION_DENIED: 1 } as GeolocationPositionError)
  }, code)
}

test('a new profile has nothing chosen, and becomes complete', async ({ page, context }) => {
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation(PUNE)
  await open(page)
  await expect(page.getByText('0 of 5 required details saved')).toBeVisible()
  const missing = page.getByRole('list', { name: 'Genie still needs:' })
  await expect(missing.getByRole('button')).toHaveText([
    'Diet',
    'Allergies',
    'Address',
    'City',
    'Exact location',
  ])
  await expect(page.getByRole('radio', { checked: true })).toHaveCount(1) // No limit.
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(0)
  await expect(page.getByText('Not answered yet.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Ask Genie' })).toHaveCount(0)

  await missing.getByRole('button', { name: 'City' }).click()
  await expect(page.getByLabel('City')).toBeFocused()

  // An incomplete profile can be saved too.
  await diet(page, 'Jain').check()
  await expect(page.getByText('You have unsaved changes')).toBeVisible()
  await expect(missing).toContainText('Diet: save to finish')
  await expect(page.getByText('0 of 5')).toBeVisible()
  await saveAndWait(page)
  await expect(page.getByText('1 of 5')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Ask Genie' })).toHaveCount(0)

  await allergy(page, 'No allergies').check()
  await page.getByLabel('Address').fill('12 Test Road')
  await page.getByLabel('City').selectOption('Pune')
  await locate(page).click()
  await expect(page.getByText('Current location added.')).toBeVisible()
  await expect(page.getByText('Location: 18.52040, 73.85670')).toBeVisible()
  await expect(page.getByLabel('Latitude')).toBeHidden()
  await saveAndWait(page)
  await expect(page.getByText('Your profile is complete')).toBeVisible()
  expect(await saved(page)).toMatchObject({
    diet: 'jain',
    allergens: [],
    ...PUNE,
    budget: null,
    missing_fields: [],
  })

  await page.reload()
  await expect(diet(page, 'Jain')).toBeChecked()
  await expect(allergy(page, 'No allergies')).toBeChecked()
  await expect(page.getByLabel('Address')).toHaveValue('12 Test Road')
  await page.getByRole('link', { name: 'Ask Genie' }).click()
  await expect(page).toHaveURL('/')
})

test('each diet is saved as its own value', async ({ page }) => {
  await open(page)
  for (const [name, value] of [
    ['Vegetarian', 'veg'],
    ['Jain', 'jain'],
    ['Eggetarian', 'eggetarian'],
    ['Non-vegetarian', 'nonveg'],
  ] as const) {
    await diet(page, name).check()
    await saveAndWait(page)
    expect((await saved(page)).diet).toBe(value)
    await expect(page.locator('.diet:has(:checked)')).toHaveCount(1)
  }
})

test('several allergies, none, and no answer', async ({ page }) => {
  await open(page)
  for (const name of ['Dairy', 'Egg', 'Gluten', 'Peanut', 'Shellfish', 'Soy', 'Tree nuts']) {
    await allergy(page, name).check()
  }
  await saveAndWait(page)
  expect((await saved(page)).allergens).toHaveLength(7)

  await allergy(page, 'No allergies').check()
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(1)
  await saveAndWait(page)
  expect((await saved(page)).allergens).toEqual([])

  await allergy(page, 'Soy').check()
  await expect(allergy(page, 'No allergies')).not.toBeChecked()
  // Removing the last one is not the same as having none.
  await allergy(page, 'Soy').uncheck()
  await expect(allergy(page, 'No allergies')).not.toBeChecked()
  await expect(page.getByText('Not answered yet.')).toBeVisible()
  await saveAndWait(page)
  expect((await saved(page)).allergens).toBeNull()

  await expect(page.getByText('Genie can check only these seven.')).toBeVisible()
  await expect(page.getByText('it does not protect you in other chats')).toBeVisible()
})

test('the budget changes only when the user changes it', async ({ page }) => {
  await open(page, COMPLETE)
  const amount = page.getByLabel('Custom amount in rupees')
  await expect(amount).toHaveValue('450.50')
  await expect(page.getByText('unsaved changes')).toHaveCount(0)
  await diet(page, 'Jain').check()
  const request = page.waitForRequest((request) => request.method() === 'PATCH')
  await saveAndWait(page)
  expect((await request).postDataJSON()).toEqual({ diet: 'jain' })
  expect((await saved(page)).budget).toBe('450.50')

  for (const [name, value] of [
    ['₹200', '200.00'],
    ['₹300', '300.00'],
    ['₹500', '500.00'],
    ['₹1,000', '1000.00'],
  ] as const) {
    await page.getByRole('radio', { name }).check()
    await saveAndWait(page)
    expect((await saved(page)).budget).toBe(value)
  }

  // An empty field is a mistake, not a removed limit.
  for (const wrong of ['', '0', 'cheap', '10.555']) {
    await amount.fill(wrong)
    await save(page).click()
    await expect(amount).toBeFocused()
    await expect(amount).toHaveAttribute('aria-invalid', 'true')
    expect((await saved(page)).budget).toBe('1000.00')
  }
  await amount.fill('725.5')
  await saveAndWait(page)
  expect((await saved(page)).budget).toBe('725.50')

  await page.getByRole('radio', { name: 'No limit' }).check()
  await saveAndWait(page)
  expect((await saved(page)).budget).toBeNull()
})

test('blocked location access leaves the manual way', async ({ page }) => {
  await failToLocate(page, 1)
  await open(page)
  await locate(page).click()
  await expect(page.getByText('Location access is blocked.')).toBeVisible()
  await expect(page.getByLabel('Latitude')).toHaveValue('')

  await page.getByLabel('Latitude').fill('18.5')
  await save(page).click()
  await expect(page.getByLabel('Longitude')).toBeFocused()
  await page.getByLabel('Longitude').fill('99')
  await manual(page).click()
  await save(page).click()
  // The section opens again, because the mistake is inside.
  await expect(page.getByLabel('Longitude')).toBeFocused()
  await expect(page.getByText('Enter a number from 68 to 98')).toBeVisible()
  await page.getByLabel('Longitude').fill('73.8')
  await saveAndWait(page)
  expect(await saved(page)).toMatchObject({ latitude: 18.5, longitude: 73.8 })
})

test('a location that is not available keeps the saved one', async ({ page }) => {
  await failToLocate(page, 2)
  await open(page, COMPLETE)
  await locate(page).click()
  await expect(page.getByText('Your location is not available right now.')).toBeVisible()
  await expect(page.getByLabel('Latitude')).toHaveValue('18.5204')
  await expect(page.getByText('unsaved changes')).toHaveCount(0)
})

test('a location outside India is not used', async ({ page, context }) => {
  await context.grantPermissions(['geolocation'])
  await context.setGeolocation({ latitude: 52.52, longitude: 13.4 })
  await open(page)
  await locate(page).click()
  await expect(page.getByText('You seem to be outside India')).toBeVisible()
  await expect(page.getByLabel('Latitude')).toHaveValue('')
})

test('a slow location is shown, and does not replace what was typed', async ({ page }) => {
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (onSuccess) => {
      const position = { coords: { latitude: 19, longitude: 72 } } as GeolocationPosition
      Object.assign(window, { answer: () => onSuccess(position) })
    }
  })
  const answer = () => page.evaluate(() => (window as unknown as { answer(): void }).answer())
  await open(page)
  await locate(page).click()
  await expect(page.getByText('Finding your location…')).toBeVisible()
  await expect(locate(page)).toHaveAttribute('aria-disabled', 'true')
  await answer()
  await expect(page.getByText('Location: 19.00000, 72.00000')).toBeVisible()

  await locate(page).click()
  await manual(page).click()
  await page.getByLabel('Latitude').fill('18.5')
  await answer()
  await expect(page.getByLabel('Latitude')).toHaveValue('18.5')
})

test('another city removes the old location, and says so', async ({ page }) => {
  await open(page, COMPLETE)
  await manual(page).click()
  await page.getByLabel('City').selectOption('Mumbai')
  await expect(page.getByText('The exact location in Pune was removed')).toBeVisible()
  await expect(page.getByLabel('Latitude')).toHaveValue('')
  await expect(page.getByLabel('Longitude')).toHaveValue('')

  await expect(page.getByText('You removed: exact location')).toBeVisible()

  await page.getByLabel('City').selectOption('Pune')
  await expect(page.getByLabel('Latitude')).toHaveValue('18.5204')
  await expect(page.getByText('You removed:')).toHaveCount(0)
  await expect(page.getByText('unsaved changes')).toHaveCount(0)

  // Not a way around it.
  await page.getByLabel('City').selectOption('')
  await page.getByLabel('City').selectOption('Mumbai')
  await expect(page.getByLabel('Latitude')).toHaveValue('')
  await saveAndWait(page)
  expect(await saved(page)).toMatchObject({
    city: 'Mumbai',
    latitude: null,
    longitude: null,
    missing_fields: ['latitude', 'longitude'],
  })
  await expect(page.getByText('4 of 5')).toBeVisible()

  await page.getByLabel('Latitude').fill('19.076')
  await page.getByLabel('Longitude').fill('72.8777')
  await saveAndWait(page)
  await expect(page.getByText('Your profile is complete')).toBeVisible()
})

test('a failed save keeps everything, and never claims success', async ({ page }) => {
  await open(page, COMPLETE)
  await diet(page, 'Eggetarian').check()
  await page.getByLabel('Address').fill('7 New Street')

  await page.route('**/api/profile', (route) => route.abort())
  await save(page).click()
  await expect(page.getByRole('alert')).toContainText('cannot be reached')
  await expect(page.getByText('Preferences saved')).toHaveCount(0)
  await expect(diet(page, 'Eggetarian')).toBeChecked()
  await expect(page.getByLabel('Address')).toHaveValue('7 New Street')
  await expect(page.getByText('You have unsaved changes')).toBeVisible()
  await page.unroute('**/api/profile')

  // The backend refuses one field.
  await page.route('**/api/profile', (route) =>
    route.fulfill({
      status: 422,
      json: { detail: [{ loc: ['body', 'delivery_address'], msg: 'Value error, Not like this' }] },
    }),
  )
  await save(page).click()
  await expect(page.getByLabel('Address')).toBeFocused()
  await expect(page.getByLabel('Address')).toHaveAccessibleDescription('Not like this')
  await page.unroute('**/api/profile')

  // Slow, and clicked twice.
  let requests = 0
  await page.route('**/api/profile', async (route) => {
    requests += 1
    await new Promise((resolve) => setTimeout(resolve, 700))
    await route.continue()
  })
  await save(page).dblclick()
  await expect(page.getByRole('button', { name: 'Saving…' })).toBeDisabled()
  await expect(page.getByText('Preferences saved')).toHaveCount(0)
  // What is typed meanwhile stays, and is not reported as saved.
  await page.getByLabel('Address').fill('8 New Street')
  await expect(save(page)).toBeEnabled()
  await expect(page.getByText('You have unsaved changes')).toBeVisible()
  await expect(page.getByLabel('Address')).toHaveValue('8 New Street')
  expect(requests).toBe(1)
  expect(await saved(page)).toMatchObject({ diet: 'eggetarian', delivery_address: '7 New Street' })
  await saveAndWait(page)
  await page.reload()
  await expect(page.getByLabel('Address')).toHaveValue('8 New Street')
})

test('a session that ends while saving keeps the input', async ({ page }) => {
  await open(page, COMPLETE)
  const { Authorization } = await authorization(page)
  await page.getByLabel('Address').fill('7 New Street')
  await page.route('**/api/profile', (route) =>
    route.continue({ headers: { ...route.request().headers(), authorization: 'Bearer expired' } }),
  )
  await save(page).click()
  await expect(page).toHaveURL('/login')
  await page.unroute('**/api/profile')
  // This user has no password, so the test answers for the backend.
  await page.route('**/api/auth/login', (route) =>
    route.fulfill({ json: { access_token: Authorization.slice(7), expires_in: 3600 } }),
  )
  await page.getByLabel('Email').fill('user@example.com')
  await page.getByLabel('Password', { exact: true }).fill('any password')
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByLabel('Address')).toHaveValue('7 New Street')
  await expect(page.getByText('You have unsaved changes')).toBeVisible()
  await saveAndWait(page)
  await page.reload()
  await expect(page.getByLabel('Address')).toHaveValue('7 New Street')
})

test('only the keyboard', async ({ page }) => {
  await open(page, { ...COMPLETE, diet: null, allergens: null })
  await page.getByRole('button', { name: 'Diet' }).focus()
  await page.keyboard.press('Enter')
  await expect(diet(page, 'Vegetarian')).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(diet(page, 'Jain')).toBeChecked()
  await page.keyboard.press('Tab')
  await expect(allergy(page, 'Dairy')).toBeFocused()
  await page.keyboard.press('Space')
  await expect(allergy(page, 'Dairy')).toBeChecked()
  await page.getByLabel('Address').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByText('Preferences saved')).toBeVisible()
  expect(await saved(page)).toMatchObject({ diet: 'jain', allergens: ['dairy'] })
})

for (const [width, height] of [
  [320, 568],
  [390, 844],
  [820, 1180],
  [1024, 768],
  [1440, 900],
] as const) {
  test(`accessible and fits at ${width} pixels`, async ({ page }) => {
    await failToLocate(page, 1)
    await page.setViewportSize({ width, height })
    await open(page)
    await check(page)
    // Every state that adds something.
    await diet(page, 'Vegetarian').check()
    await allergy(page, 'Tree nuts').check()
    await locate(page).click()
    await page.getByLabel('Latitude').fill('99')
    await page.getByLabel('Custom amount in rupees').fill('0')
    await save(page).click()
    await expect(page.getByText('Enter an amount above zero')).toBeVisible()
    await check(page)

    // The page ends above the navigation, so nothing covers the button.
    const amount = page.getByLabel('Custom amount in rupees')
    const start = await amount.evaluate((one) => {
      const unit = one.previousElementSibling!.getBoundingClientRect()
      const padding = parseFloat(getComputedStyle(one).paddingLeft)
      return one.getBoundingClientRect().left + padding - unit.right
    })
    expect(start, 'the amount starts after the rupee sign').toBeGreaterThan(0)
    await save(page).scrollIntoViewIfNeeded()
    await save(page).click({ trial: true })
    const small = await page
      .locator('.profile :is(button, summary, select, .option, .field input)')
      .evaluateAll((all) =>
        all.filter((one) => one.getBoundingClientRect().height < 44).map((one) => one.outerHTML),
      )
    expect(small, 'every control is at least 44 pixels high').toEqual([])
  })
}

async function check(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([])
  const wide = await page.evaluate(() => {
    const main = document.querySelector('main')!
    const root = document.documentElement
    return [main.scrollWidth - main.clientWidth, root.scrollWidth - root.clientWidth]
  })
  expect(Math.max(...wide), 'nothing is wider than the screen').toBeLessThanOrEqual(0)
}
