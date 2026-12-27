import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import ChatProblem from './ChatProblem'
import OrderPlaced from './OrderPlaced'
import type { Problem } from './state'

afterEach(cleanup)

const FAILED = { kind: 'model_unavailable', until: 0, text: 'Noodles', mayHaveChanged: false } as const

function show(problem: Problem, props = {}) {
  const chat = { retry: vi.fn(), reload: vi.fn(), startNew: vi.fn() }
  const onReview = vi.fn()
  const all = { problem, chat, hasItems: true, isBlocked: false, onReview, ...props }
  render(<ChatProblem {...all} />, { wrapper: MemoryRouter })
  return { chat, onReview }
}
const button = (name: string | RegExp) => screen.queryByRole<HTMLButtonElement>('button', { name })

test('without a language model, everything that works is within reach', () => {
  const { chat, onReview } = show(FAILED)

  expect(screen.getByRole('alert').textContent).toContain('language model is not available')
  fireEvent.click(button('Try again')!)
  fireEvent.click(button('Review order')!)

  expect(chat.retry).toHaveBeenCalledOnce()
  expect(onReview).toHaveBeenCalledOnce()
  expect(screen.getByRole('link', { name: 'See my orders' }).getAttribute('href')).toBe('/orders')
})

test('the countdown waits, and is not read out every second', () => {
  show({ ...FAILED, until: Date.now() + 5000 })

  expect(button(/^Try again in/)!.disabled).toBe(true)
  expect(screen.getByRole('alert').textContent).not.toContain('second')
})

test('after a possible change of the cart, the message is not offered again', () => {
  show({ ...FAILED, mayHaveChanged: true })

  expect(button(/Try again/)).toBeNull()
  expect(screen.getByRole('alert').textContent).toContain('your message is not sent again')
  expect(button('Review order')).toBeTruthy()
})

test('an empty cart cannot be reviewed', () => {
  show(FAILED, { hasItems: false })

  expect(button('Review order')).toBeNull()
})

test('a placed order shows what the server saved', () => {
  const item = {
    dish_id: 'D1',
    name: 'Chicken Noodles',
    unit_price: '250.00',
    quantity: 9,
    line_total: '2250.00',
  }
  const order = {
    id: 'order-1',
    restaurant: 'Spice Corner',
    items: [item],
    total: '2250.00',
    eta_minutes: 25,
  }
  render(<OrderPlaced order={order} />, { wrapper: MemoryRouter })

  const text = screen.getByRole('region', { name: 'Order placed' }).textContent
  for (const part of ['Spice Corner', '9 ×', '₹250 each', '₹2,250', '25 minutes', 'order-1']) {
    expect(text).toContain(part)
  }
  expect(screen.getByRole('link', { name: 'Track your order' }).getAttribute('href')).toBe('/orders')
})
