import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { request, toLocalTime } from '../api/client'
import type { Question } from '../api/types'
import OrderReview from './OrderReview'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const inMinutes = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString()

function show(question: Partial<Question> = {}, props = {}) {
  const all = {
    question: {
      action: 'order' as const,
      restaurant: 'Spice Corner',
      items: [
        { dish_id: 'D1', name: 'Noodles', unit_price: '250.00', quantity: 2, line_total: '500.00' },
        { dish_id: 'D2', name: 'Rice', unit_price: '99.50', quantity: 1, line_total: '99.50' },
      ],
      total: '599.50',
      address: '12 Test Road',
      eta_minutes: 25,
      step: 1,
      total_steps: 1,
      expires_at: inMinutes(5),
      may_have_happened: false,
      ...question,
    },
    isOpen: true,
    isSending: false,
    isOutdated: false,
    isDisabled: false,
    onAnswer: vi.fn(),
    onReview: vi.fn(),
    ...props,
  }
  render(<OrderReview {...all} />)
  return all
}

const buttons = () => screen.queryAllByRole<HTMLButtonElement>('button')
const names = () => buttons().map((button) => button.textContent)

test('the review shows the whole order, and opening it approves nothing', () => {
  const { onAnswer, onReview } = show()

  const card = screen.getByRole('region', { name: 'Check your order' }).textContent
  for (const text of ['Spice Corner', '2 ×Noodles₹500', '1 ×Rice₹99.50', 'Total₹599.50']) {
    expect(card).toContain(text)
  }
  for (const text of ['12 Test Road', '25 minutes', 'Waiting for your approval']) {
    expect(card).toContain(text)
  }
  expect(card).toContain('Nothing has been ordered yet.')
  expect(names()).toEqual(['Confirm & place order · ₹599.50', 'Not now'])
  // Enter or a second click must not approve it.
  expect(document.activeElement).toBe(screen.getByRole('heading'))
  expect(onAnswer).not.toHaveBeenCalled()
  expect(onReview).not.toHaveBeenCalled()
})

test('each button gives its own answer', () => {
  const { onAnswer } = show()

  fireEvent.click(buttons()[1])
  expect(onAnswer).toHaveBeenLastCalledWith('No')
  fireEvent.click(buttons()[0])
  expect(onAnswer).toHaveBeenLastCalledWith('Yes')
})

test('while the approval is on its way, nothing can be pressed or is claimed', () => {
  const { onAnswer } = show({}, { isOpen: false, isSending: true })

  expect(names()).toEqual(['Sending your approval…', 'Not now'])
  for (const button of buttons()) {
    expect(button.disabled).toBe(true)
    fireEvent.click(button)
  }
  expect(onAnswer).not.toHaveBeenCalled()
  expect(screen.getByText(/only when Genie confirms it/)).toBeTruthy()
})

test('an old review has no controls, and does not say whether it was ordered', () => {
  show({}, { isOpen: false })

  expect(buttons()).toEqual([])
  expect(screen.queryByRole('region')).toBeNull()
  expect(screen.getByText('No longer active')).toBeTruthy()
  expect(screen.queryByText(/ordered yet/)).toBeNull()
})

test('after a change, only a new review is possible', () => {
  const { onReview } = show({}, { isOutdated: true })

  expect(names()).toEqual(['Review again', 'Not now'])
  expect(screen.getByText(/has changed since this preview/)).toBeTruthy()
  fireEvent.click(buttons()[0])
  expect(onReview).toHaveBeenCalledOnce()
})

test('the approval disappears when the preview expires', () => {
  vi.useFakeTimers()
  show({ expires_at: inMinutes(5) })
  act(() => vi.advanceTimersByTime(4 * 60_000))
  expect(names()[0]).toContain('Confirm')

  act(() => vi.advanceTimersByTime(61_000))

  expect(names()).toEqual(['Review again', 'Not now'])
  expect(screen.getByText(/This preview has expired/)).toBeTruthy()
})

test('after a lost answer, checking stays possible and nothing is claimed', () => {
  show({ may_have_happened: true, expires_at: inMinutes(-5) }, { isOutdated: true })

  expect(names()).toEqual(['Check now', 'Not now'])
  expect(screen.getByRole('region', { name: 'Check what happened' }).textContent).toContain(
    'Checking never orders twice',
  )
  expect(screen.queryByText(/Nothing has been ordered/)).toBeNull()
})

test('a wrong clock on this device does not make a preview expire', async () => {
  vi.useFakeTimers({ now: Date.parse('2026-12-26T12:00:00Z') })
  const headers = { Date: 'Sat, 26 Dec 2026 10:00:00 GMT' }
  vi.stubGlobal('fetch', () => Promise.resolve(Response.json({}, { headers })))
  await request('/cart')

  expect(new Date(toLocalTime('2026-12-26T10:05:00Z')).toISOString()).toBe(
    '2026-12-26T12:05:00.000Z',
  )
})
