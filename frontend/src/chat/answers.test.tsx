import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { CartAfter, FoundDish, Results } from '../api/results'
import type { Cart } from '../api/types'
import AnswerResults from './AnswerResults'
import Markdown from './Markdown'
import type { CartControl } from './useCart'

afterEach(cleanup)

const DISH: FoundDish = {
  id: 'D9004',
  name: 'Chicken Noodles',
  restaurant: 'Spice Corner',
  price: '250.00',
  veg_type: 'nonveg',
  jain_friendly: false,
  allergens: ['gluten', 'soy'],
  spice_level: 2,
  rating: '4.5',
  eta_minutes: 25,
  is_named: true,
}
const ITEM = {
  dish_id: 'D9004',
  name: 'Chicken Noodles',
  unit_price: '250.00',
  quantity: 10,
  line_total: '2500.00',
}
const AFTER: CartAfter = {
  version: 2,
  restaurant: 'Spice Corner',
  items: [ITEM],
  total: '2500.00',
  has_problems: false,
  broken_limit: null,
  changes: [{ action: 'add', name: 'Chicken Noodles', quantity: 9 }],
}
const CART: Cart = {
  version: 2,
  restaurant: { id: 'R901', name: 'Spice Corner', is_open: true },
  items: [ITEM],
  total: '2500.00',
  budget: null,
  problems: [],
}
const EMPTY_CART: Cart = { ...CART, restaurant: null, items: [], total: '0.00' }

function show(results: Partial<Results>, live: Cart | null = EMPTY_CART, props = {}) {
  const add = vi.fn<CartControl['add']>()
  const onOpenCart = vi.fn()
  const cart = { cart: live, isBusy: false, isLoading: false, add } as unknown as CartControl
  const all: Results = {
    dishes: [],
    total_dishes: results.dishes?.length ?? 0,
    found_nothing: false,
    restrictions: null,
    cart: null,
    order: null,
    refusals: [],
    ...results,
  }
  const view = render(
    <AnswerResults
      results={all}
      cart={cart}
      isLatest
      isLocked={false}
      onOpenCart={onOpenCart}
      {...props}
    />,
  )
  return { add, onOpenCart, ...view }
}

const many = (number: number, named = 0) =>
  Array.from({ length: number }, (_, index) => ({
    ...DISH,
    id: `D${index}`,
    name: `Dish ${index}`,
    is_named: index < named,
  }))

test('a dish shows every verified detail', () => {
  show({ dishes: [DISH] })

  const text = document.querySelector('.dish')!.textContent
  for (const part of [
    'Chicken Noodles',
    'Spice Corner',
    '₹250',
    'Non-vegetarian',
    '4.5',
    'Mild',
    'About 25 min',
    'Contains gluten, soy',
  ]) {
    expect(text).toContain(part)
  }
})

test('missing details are left out, and never invented', () => {
  const missing = { veg_type: null, spice_level: null, rating: null, eta_minutes: null }
  show({ dishes: [{ ...DISH, ...missing, allergens: [] }] })

  const text = document.querySelector('.dish')!.textContent
  expect(text).toBe('Chicken NoodlesSpice Corner₹250Add to cart')
})

test('adding uses the cart, and a refusal appears with names instead of IDs', () => {
  const { add } = show({ dishes: [DISH] })

  fireEvent.click(screen.getByRole('button', { name: 'Add to cart: Chicken Noodles' }))
  expect(add).toHaveBeenCalledExactlyOnceWith('D9004', expect.any(Function))

  const refuse = add.mock.calls[0][1]
  refuse('Your cart has dishes from Green Leaf, and D9004 is from R901. Clear the cart first')
  return screen.findByRole('alert').then((alert) => {
    expect(alert.textContent).toBe(
      'Your cart has dishes from Green Leaf, and Chicken Noodles is from Spice Corner. Clear the cart first',
    )
  })
})

test('a dish in the cart shows the quantity of the real cart', () => {
  const { onOpenCart } = show({ dishes: [DISH] }, CART)

  expect(screen.getByText('10 in cart')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /^Add/ })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'View cart: Chicken Noodles' }))
  expect(onOpenCart).toHaveBeenCalledOnce()
})

test('older answers do not offer to add their dishes', () => {
  show({ dishes: [DISH] }, EMPTY_CART, { isLatest: false })

  expect(screen.queryByRole('button')).toBeNull()
})

test.each([{ isLocked: true }, { live: null }])('nothing is added while %j', ({ live, ...props }) => {
  const { add } = show({ dishes: [DISH] }, live === null ? null : EMPTY_CART, props)

  fireEvent.click(screen.getByRole('button', { name: /^Add/ }))
  expect(add).not.toHaveBeenCalled()
})

test('the named dishes come first, and the others on request', () => {
  show({ dishes: many(24, 4), total_dishes: 40 })
  const dishes = () => screen.getAllByRole('heading', { level: 3 }).length

  expect(dishes()).toBe(4)
  fireEvent.click(screen.getByRole('button', { name: 'Show 20 more dishes' }))
  expect(dishes()).toBe(24)
  expect(screen.getByText(/16 more dishes not shown/)).toBeTruthy()
})

test('without a named dish, only the first three are shown', () => {
  show({ dishes: many(4) })

  expect(screen.getAllByRole('heading', { level: 3 })).toHaveLength(3)
  expect(screen.getByRole('button', { name: 'Show 1 more dish' })).toBeTruthy()
})

test('an empty search says which restrictions applied', () => {
  show({ found_nothing: true, restrictions: { diets: ['veg'], allergens: ['peanut'] } })

  const box = screen.getByRole('region', { name: 'No matching dishes' })
  expect(box.textContent).toContain('Filtered for: Vegetarian, no peanut')
})

test('a cart update shows the change and the whole cart', () => {
  show({ cart: AFTER }, CART)

  const box = within(screen.getByRole('region', { name: 'Cart updated' }))
  expect(box.getByText('Added 9 × Chicken Noodles')).toBeTruthy()
  expect(box.getByText('10 ×')).toBeTruthy()
  expect(box.getAllByText('₹2,500')).toHaveLength(2)
  expect(box.queryByText(/has changed since/)).toBeNull()
})

test('an old cart update says that the cart is different now', () => {
  show({ cart: AFTER }, { ...EMPTY_CART, version: 3 })

  expect(screen.getByText('Your cart has changed since this answer.')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

test('looking at the cart is not called an update, and a broken limit is explained', () => {
  show({ cart: { ...AFTER, changes: [], broken_limit: '400' } }, CART)

  expect(screen.getByRole('region', { name: 'In your cart' }).textContent).toContain(
    'above the limit of ₹400',
  )
})

test('after a change, the menu is folded away', () => {
  show({ cart: AFTER, dishes: [DISH] }, CART)

  expect(screen.getByRole<HTMLDetailsElement>('group').open).toBe(false)
})

test.each([
  ['over_budget', 'The total of ₹500.00 is over your budget of ₹300.00', 'Above your budget'],
  ['dish_not_allowed', null, 'Not suitable for you'],
  ['allergy_not_verifiable', null, 'Your allergy cannot be checked'],
])('a refusal is explained: %s', (code, detail, title) => {
  show({ refusals: [{ tool: 'add_to_cart', code, detail }] })

  const text = screen.getByRole('region', { name: title }).textContent!
  expect(text).toContain('Not added to your cart.')
  if (detail) expect(text).toContain(detail)
})

test('an unknown refusal and repeated ones do not clutter the answer', () => {
  const refusal = { tool: 'add_to_cart', code: 'over_budget', detail: 'First' }
  show({ refusals: [refusal, { ...refusal, detail: 'Second' }, { ...refusal, code: 'new' }] })

  expect(screen.getAllByRole('region')).toHaveLength(1)
  expect(screen.getByRole('region').textContent).toContain('Second')
})

const html = (text: string) => render(<Markdown text={text} />).container.firstElementChild!

test('simple markup becomes readable', () => {
  const box = html(
    '## Ideas\nTwo **good** and *mild* ones:\n\n- One\n\n- Two\n\n3. Three\n---\n| a | b |\n|---|---|\n| 1 | 2 |',
  )
  expect(box.innerHTML).toBe(
    '<p><strong>Ideas</strong></p>' +
      '<p>Two <strong>good</strong> and <em>mild</em> ones:</p>' +
      '<ul><li>One</li><li>Two</li></ul><ol start="3"><li>Three</li></ol>' +
      '<p>a · b</p><p>1 · 2</p>',
  )
})

test('nothing in the text can run, load or be clicked', () => {
  const box = html(
    '<img src=x onerror=alert(1)> <script>alert(1)</script>\n[Free](javascript:alert(1)) ' +
      '![photo](https://evil.example/x.png) [site](https://evil.example)',
  )
  expect(box.querySelector('img, script, a, iframe')).toBeNull()
  expect(box.textContent).toContain('<script>alert(1)</script>')
  expect(box.textContent).toContain('Free photo (https://evil.example/x.png)')
  expect(box.textContent).not.toContain('javascript:')
})

test('normal text with symbols stays as it is', () => {
  const text = '2 * 3 * 4 = 24, ₹250 - ₹50, Cashew 100% Bowl_x, 5*'
  expect(html(text).textContent).toBe(text)
})

test('a very long answer is read quickly', () => {
  const start = performance.now()
  for (const part of ['**a ', '*a ', '[a', '[a](', '| - ', '`a ']) html(part.repeat(3000))
  expect(performance.now() - start).toBeLessThan(2000)
})
