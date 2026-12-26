import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Question } from '../api/types'
import QuestionCard from './QuestionCard'
import { describeStep } from './steps'

afterEach(cleanup)

const QUESTION: Question = {
  action: 'order',
  restaurant: 'Spice Corner',
  items: [],
  total: '2250.00',
  address: '12 Test Road',
  eta_minutes: 30,
  step: 1,
  total_steps: 2,
  may_have_happened: false,
}

const step = { tool: 'add_to_cart', isDone: true, code: null, detail: null }

test.each([
  [{ ...step, isDone: false }, 'running', 'Updating your cart…'],
  [{ ...step, detail: '2 items' }, 'done', 'Updated your cart: 2 items'],
  [{ ...step, code: 'over_budget' }, 'refused', 'Updating your cart: it is above your budget'],
  [{ ...step, code: 'approval_required' }, 'waiting', 'Your approval is needed'],
  [{ ...step, code: 'brand_new' }, 'refused', 'Updating your cart: this was not possible'],
  [{ ...step, tool: 'brand_new' }, 'done', 'Done'],
])('steps are described in words: %j', (input, state, text) => {
  expect(describeStep(input)).toEqual({ state, text })
})

function card(question: Partial<Question>, props = {}) {
  const all = { isOpen: true, isOutdated: false, isDisabled: false, onAnswer: vi.fn(), ...props }
  render(<QuestionCard question={{ ...QUESTION, ...question }} onReview={vi.fn()} {...all} />)
  return all
}

test('a question never puts the focus on the button that approves it', () => {
  const { onAnswer } = card({})

  expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Check your order' }))
  fireEvent.click(screen.getByRole('button', { name: 'Yes, continue' }))
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('Yes')
})

test('only the last question names the price on its button', () => {
  card({ step: 2 })

  expect(screen.getByRole('button', { name: 'Place order · ₹2,250' })).toBeTruthy()
})

test('an old question cannot be answered', () => {
  card({}, { isOpen: false })

  expect(screen.queryByRole('button')).toBeNull()
})

test('an outdated preview can only be reviewed again', () => {
  card({}, { isOutdated: true })

  expect(screen.getAllByRole('button').map((button) => button.textContent)).toEqual([
    'Review again',
  ])
})
