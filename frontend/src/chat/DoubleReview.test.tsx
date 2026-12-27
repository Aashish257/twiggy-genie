import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Question } from '../api/types'
import DoubleReview from './DoubleReview'

const NOW = new Date('2026-12-26T10:00:00Z')
const QUESTION: Question = {
  action: 'order',
  restaurant: 'Spice Corner',
  items: [
    { dish_id: 'D1', name: 'Chicken Noodles', unit_price: '250.25', quantity: 9, line_total: '2252.25' },
  ],
  total: '2252.25',
  address: '12 Test Road',
  eta_minutes: 25,
  step: 1,
  total_steps: 2,
  expires_at: '2026-12-26T10:05:00Z',
  may_have_happened: false,
}
const FINAL = { step: 2 }

beforeEach(() => void vi.useFakeTimers({ now: NOW }))
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

function show(question: Partial<Question>, props = {}) {
  const all = {
    isOpen: true,
    isSending: false,
    isOutdated: false,
    isDisabled: false,
    onAnswer: vi.fn(),
    onReview: vi.fn(),
    ...props,
  }
  render(<DoubleReview question={{ ...QUESTION, ...question }} {...all} />)
  return all
}

const buttons = () => screen.queryAllByRole('button').map((button) => button.textContent)
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name })

test('the first step explains itself and never offers to place the order', () => {
  const { onAnswer } = show({})

  expect(buttons()).toEqual(['Continue to final approval', 'Not now'])
  expect(screen.getByText('This order is above ₹2,000')).toBeTruthy()
  expect(screen.getByText(/Continuing does not place the order/)).toBeTruthy()
  expect(document.querySelector('[aria-current=step]')!.textContent).toContain('Review')
  expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Review your order' }))
  fireEvent.click(button('Continue to final approval'))
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('Yes')
})

test('the final step shows the exact amount, and a click that began earlier does nothing', () => {
  const { onAnswer } = show(FINAL)

  expect(screen.getByText('First approval completed')).toBeTruthy()
  expect(screen.getByText('Review').textContent).toBe('Review, completed')
  expect(screen.getByRole('heading').textContent).toBe('Final order approval')
  expect(screen.getByText('Step 2 of 2')).toBeTruthy()
  expect(screen.getByText(/“Place order” places the order/)).toBeTruthy()
  fireEvent.click(button('Place order · ₹2,252.25'))
  expect(onAnswer).not.toHaveBeenCalled()

  wait(800)
  fireEvent.click(button('Place order · ₹2,252.25'))
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('Yes')
})

test.each([1, 2])('step %i shows the whole order and can be declined', (step) => {
  const { onAnswer } = show({ step })

  const card = within(screen.getByRole('region'))
  for (const text of ['Spice Corner', 'Chicken Noodles', '9 ×', '₹250.25 each', '12 Test Road', '25 minutes']) {
    expect(card.getByText(text)).toBeTruthy()
  }
  expect(document.querySelector('.total')!.textContent).toBe('Total₹2,252.25')
  fireEvent.click(button('Not now'))
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('No')
})

test('a used card has no buttons', () => {
  show({}, { isOpen: false })

  expect(buttons()).toEqual([])
  expect(screen.getByText('No longer active')).toBeTruthy()
})

test.each([
  [1, 'First approval completed'],
  [2, 'Order placed'],
])('step %i that the server has accepted says so', (step, text) => {
  show({ step }, { isOpen: false, isAccepted: true })

  expect(buttons()).toEqual([])
  expect(screen.getByText(text)).toBeTruthy()
})

test('while the approval is sent, nothing can be pressed', () => {
  show(FINAL, { isOpen: false, isSending: true, isDisabled: true })
  wait(800)

  expect(screen.getAllByRole<HTMLButtonElement>('button').every(({ disabled }) => disabled)).toBe(true)
  expect(screen.getByText(/placed only when Genie confirms it/)).toBeTruthy()
})

test.each([1, 2])('step %i expires while it is shown', (step) => {
  const { onReview } = show({ step })
  wait(299_000)
  expect(buttons()).not.toContain('Review again')

  wait(2_000)
  expect(buttons()).toEqual(['Review again', 'Not now'])
  fireEvent.click(button('Review again'))
  expect(onReview).toHaveBeenCalledOnce()
})

test.each([1, 2])('step %i cannot be approved after a change', (step) => {
  show({ step }, { isOutdated: true })

  expect(buttons()).toEqual(['Review again', 'Not now'])
})

test('after a lost answer, checking stays possible', () => {
  show({ ...FINAL, may_have_happened: true, expires_at: '2026-12-26T09:00:00Z' }, { isOutdated: true })

  expect(buttons()).toEqual(['Check now', 'Not now'])
  expect(screen.getByText('Checking never orders twice.')).toBeTruthy()
})
