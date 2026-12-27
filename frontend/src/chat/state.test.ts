import { expect, test } from 'vitest'
import type { ChatReply, Question } from '../api/types'
import { EMPTY, chatReducer } from './state'

const QUESTION: Question = {
  action: 'order',
  restaurant: 'Spice Corner',
  items: [],
  total: '250.00',
  address: '12 Test Road',
  eta_minutes: 25,
  step: 1,
  total_steps: 1,
  expires_at: null,
  may_have_happened: false,
}

test('an approval that the server did not accept leaves the question open', () => {
  const reply = { status: 'answered', reply: '', question: QUESTION, retry_after: null }
  let state = chatReducer(EMPTY, { type: 'sent', id: 'a', text: 'Review my order' })
  state = chatReducer(state, { type: 'replied', reply: reply as ChatReply, text: '', now: 0 })
  state = chatReducer(state, { type: 'sent', id: 'b', text: 'Yes' })
  expect(state.question).toBeNull()

  const problem = { kind: 'rate_limited', until: 1 } as const
  state = chatReducer(state, { type: 'taken_back', problem })

  expect(state.question).toBe(QUESTION)
  expect(state.messages.map(({ id }) => id)).toEqual(['a-user', 'a'])
})
