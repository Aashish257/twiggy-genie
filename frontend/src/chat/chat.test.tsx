import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Question } from '../api/types'
import AssistantMessage from './AssistantMessage'
import QuestionCard from './QuestionCard'
import type { ChatMessage, Running } from './state'
import { describeStep } from './steps'

afterEach(cleanup)

const QUESTION: Question = {
  action: 'cancellation',
  restaurant: 'Spice Corner',
  items: [],
  total: '2250.00',
  address: '12 Test Road',
  eta_minutes: 30,
  step: 1,
  total_steps: 1,
  may_have_happened: false,
}

const step = { tool: 'add_to_cart', isDone: true, code: null, detail: null }

test.each([
  [{ ...step, isDone: false }, true, 'running', 'Updating your cart…', null],
  [{ ...step, isDone: false }, false, 'unknown', 'Updating your cart', 'No result received'],
  [{ ...step, detail: 'Total ₹250.00' }, true, 'done', 'Updated your cart', 'Total ₹250.00'],
  [{ ...step, code: 'over_budget' }, true, 'failed', 'Updating your cart', 'It is above your budget'],
  [{ ...step, code: 'approval_required' }, true, 'waiting', 'Your approval is needed', null],
  [{ ...step, code: 'brand_new' }, true, 'failed', 'Updating your cart', 'This was not possible'],
  [{ ...step, tool: 'brand_new' }, true, 'done', 'Done', null],
])('steps are described in words: %j', (input, isLive, state, title, detail) => {
  expect(describeStep(input, isLive)).toEqual({ state, title, detail })
})

const SEARCH = { tool: 'search_restaurants', isDone: true, code: null, detail: '3 restaurants' }
const REFUSED = { ...step, code: 'over_budget' }

function answer(message: Partial<ChatMessage>, running: Partial<Running> | null) {
  const full = { id: 'm-1', role: 'assistant', text: '', steps: [], question: null, status: null }
  const live = { id: 'm-1', phase: 'thinking', isReconnecting: false }
  return (
    <AssistantMessage
      message={{ ...full, ...message } as ChatMessage}
      running={running && ({ ...live, ...running } as Running)}
    />
  )
}

test('the activity is open while Genie works, and folded away after the answer', () => {
  const steps = [SEARCH, REFUSED]
  const { rerender } = render(answer({ steps }, {}))
  expect(screen.queryByRole('group')).toBeNull()
  expect(screen.getByRole('list', { name: 'Steps' }).textContent).toContain('3 restaurants')
  expect(screen.getByText('Thinking…')).toBeTruthy()

  rerender(answer({ steps, text: 'Here you are' }, null))

  const details = screen.getByRole<HTMLDetailsElement>('group')
  expect(details.open).toBe(false)
  expect(details.querySelector('summary')!.textContent).toBe('Activity2 steps, 1 not completed')
  expect(screen.queryByText('Thinking…')).toBeNull()
})

test('without an answer, the steps stay visible and none looks as if it still runs', () => {
  render(answer({ steps: [SEARCH, { ...step, isDone: false }] }, null))

  expect(screen.queryByRole('group')).toBeNull()
  expect(screen.getByText('No result received')).toBeTruthy()
})

test('a slow answer is explained, until something new happens', () => {
  vi.useFakeTimers()
  try {
    const { rerender } = render(answer({}, {}))
    act(() => vi.advanceTimersByTime(12_000))
    expect(screen.getByText(/taking longer than usual/)).toBeTruthy()

    rerender(answer({ steps: [SEARCH] }, {}))
    expect(screen.queryByText(/taking longer than usual/)).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

test.each(['timed_out', 'tools_unavailable', 'step_limit', 'unverified'] as const)(
  'an answer that was stopped stands out: %s',
  (status) => {
    render(answer({ status, text: 'I stopped' }, null))
    expect(screen.getByText('I stopped').closest('.notice')).not.toBeNull()
  },
)

test('with a question, a problem is still explained', () => {
  const question = QUESTION
  const { rerender } = render(answer({ question, status: 'answered', text: 'As below' }, null))
  expect(screen.queryByText('As below')).toBeNull()

  rerender(answer({ question, status: 'tools_unavailable', text: 'Not reachable' }, null))
  expect(screen.getByText('Not reachable')).toBeTruthy()
})

function card(question: Partial<Question>, props = {}) {
  const all = { isOpen: true, isDisabled: false, onAnswer: vi.fn(), ...props }
  render(<QuestionCard question={{ ...QUESTION, ...question }} {...all} />)
  return all
}

test('a cancellation never puts the focus on the button that approves it', () => {
  const { onAnswer } = card({})

  expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Cancel this order?' }))
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel order' }))
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('Yes')
})

test('an old question cannot be answered', () => {
  card({}, { isOpen: false })

  expect(screen.queryByRole('button')).toBeNull()
})
