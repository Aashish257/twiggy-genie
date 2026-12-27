import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Cart, Question } from '../api/types'
import { budgetLeft, countItems, isStale, limits, withNames } from './cart'
import { useCart } from './useCart'

const cart = (quantity: number, version = quantity, more: Partial<Cart> = {}): Cart => ({
  version,
  restaurant: { id: 'R901', name: 'Spice Corner', is_open: true },
  items: [
    {
      dish_id: 'D9004',
      name: 'Chicken Noodles',
      unit_price: '250.00',
      quantity,
      line_total: `${250 * quantity}.00`,
    },
  ],
  total: `${250 * quantity}.00`,
  budget: null,
  problems: [],
  ...more,
})
const json = (body: object, status = 200) => new Response(JSON.stringify(body), { status })

const fetch = vi.fn<typeof globalThis.fetch>()
const onEdit = vi.fn()

beforeEach(() => {
  fetch.mockReset()
  onEdit.mockReset()
  vi.stubGlobal('fetch', fetch)
})
afterEach(() => vi.unstubAllGlobals())

async function open(first = cart(1)) {
  fetch.mockResolvedValueOnce(json(first))
  const { result } = renderHook(() => useCart(onEdit))
  await waitFor(() => expect(result.current.cart).toEqual(first))
  return result
}

test('two changes at the same moment are one request', async () => {
  const result = await open()
  fetch.mockResolvedValueOnce(json(cart(2)))
  act(() => {
    result.current.setQuantity('D9004', 2)
    result.current.setQuantity('D9004', 2)
    result.current.clear()
  })
  expect(result.current.isBusy).toBe(true)
  await waitFor(() => expect(result.current.isBusy).toBe(false))
  expect(fetch).toHaveBeenCalledTimes(2) // Loading, and one change.
  expect(result.current.cart?.total).toBe('500.00')
  expect(onEdit).toHaveBeenCalledTimes(1)
})

test('a refused change explains itself with names, and shows the real cart', async () => {
  const result = await open()
  fetch.mockResolvedValueOnce(json({ detail: 'D9004 contains soy', code: 'dish_not_allowed' }, 409))
  fetch.mockResolvedValueOnce(json(cart(1)))
  act(() => result.current.setQuantity('D9004', 2))
  await waitFor(() => expect(result.current.isBusy).toBe(false))
  expect(result.current.error).toBe('Chicken Noodles contains soy')
  expect(onEdit).not.toHaveBeenCalled()

  // Genie has changed the cart since.
  fetch.mockResolvedValueOnce(json(cart(3)))
  act(() => result.current.refresh())
  await waitFor(() => expect(result.current.isLoading).toBe(false))
  expect(result.current.error).toBeNull()
  expect(result.current.cart?.items[0].quantity).toBe(3)
})

test('a change whose answer was lost still makes the preview old', async () => {
  const result = await open()
  fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'))
  fetch.mockResolvedValueOnce(json(cart(2)))
  act(() => result.current.setQuantity('D9004', 2))
  await waitFor(() => expect(result.current.isBusy).toBe(false))
  expect(result.current.error).toContain('cannot be reached')
  expect(result.current.cart?.items[0].quantity).toBe(2)
  expect(onEdit).toHaveBeenCalledTimes(1)
})

test('a preview is old when it shows another cart', () => {
  const question: Question = {
    action: 'order',
    restaurant: 'Spice Corner',
    items: cart(2).items,
    total: '500.00',
    address: '12 Test Road',
    eta_minutes: 30,
    step: 1,
    total_steps: 1,
    may_have_happened: false,
  }
  expect(isStale(question, cart(2))).toBe(false)
  expect(isStale(question, cart(1))).toBe(true)
  expect(isStale(question, cart(2, 9, { items: [] }))).toBe(true)
  expect(isStale(question, null)).toBe(false)
  expect(isStale(null, cart(1))).toBe(false)
  expect(isStale({ ...question, action: 'cancellation' }, cart(1))).toBe(false)
  expect(isStale({ ...question, may_have_happened: true }, cart(1))).toBe(false)
})

test('the budget that is left, and the number of items', () => {
  expect(budgetLeft(cart(2))).toBeNull()
  expect(budgetLeft(cart(2, 2, { budget: '600.30', total: '500.10' }))).toBe(100.2)
  expect(budgetLeft(cart(2, 2, { budget: '400.00' }))).toBe(-100)
  expect(countItems(cart(3))).toBe(3)
  expect(countItems(null)).toBe(0)
})

test('only changes that can succeed are offered', () => {
  const problem = (code: string, dish_id: string | null = null) =>
    cart(2, 2, { problems: [{ code, message: '', dish_id }] })
  const both = { canDecrease: true, canIncrease: true }
  const none = { canDecrease: false, canIncrease: false }
  expect(limits(cart(2), 'D9004', 2)).toEqual(both)
  expect(limits(cart(2), 'D9004', 1)).toEqual({ ...both, canDecrease: false })
  expect(limits(cart(2), 'D9004', 20)).toEqual({ ...both, canIncrease: false })
  expect(limits(problem('over_budget'), 'D9004', 2)).toEqual({ ...both, canIncrease: false })
  expect(limits(problem('dish_not_allowed', 'D9004'), 'D9004', 2)).toEqual(none)
  expect(limits(problem('dish_not_allowed', 'D9001'), 'D9004', 2)).toEqual(both)
  expect(limits(problem('restaurant_closed'), 'D9004', 2)).toEqual(none)
  expect(limits(problem('profile_incomplete'), 'D9004', 2)).toEqual(none)
})

test('an ID without a known name stays', () => {
  expect(withNames('D9004 and D9999 from R901', cart(1))).toBe(
    'Chicken Noodles and D9999 from Spice Corner',
  )
})
