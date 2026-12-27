import type { Results } from '../api/results'
import type { ChatReply, Conversation, Question, TurnEvent, TurnStatus } from '../api/types'

export interface Step {
  tool: string
  isDone: boolean
  code: string | null
  detail: string | null
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  steps: Step[]
  question: Question | null
  /** How the answer ended. Unknown while it is running, and for older messages. */
  status: TurnStatus | null
  /** What the tools returned. Null while it is running, and for the user's messages. */
  results: Results | null
}

/** The message that Genie is answering. */
export interface Running {
  id: string
  /** What the server last reported. Before that, it is only being contacted. */
  phase: 'contacting' | 'working' | 'thinking'
  isReconnecting: boolean
}

/** Why the last message could not be answered, and what the user can do about it. */
export type Problem =
  | { kind: 'rate_limited'; until: number }
  | { kind: 'model_unavailable'; until: number; text: string; mayHaveChanged: boolean }
  | { kind: 'not_delivered'; id: string; input: Input }
  | { kind: 'disconnected'; id: string }
  | { kind: 'conversation_full' }
  | { kind: 'conversation_lost' }
  | { kind: 'unreachable' }
  | { kind: 'other'; text: string }

export type Input =
  | { message: string }
  /** A button of the question that is shown. */
  | { answer: 'Yes' | 'No' }
  | { action: 'review_order' }

export interface ChatState {
  isLoading: boolean
  messages: ChatMessage[]
  running: Running | null
  /** What a "yes" would approve now. */
  question: Question | null
  /** The user changed the cart after the question was asked. */
  isOutdated: boolean
  problem: Problem | null
}

export const EMPTY: ChatState = {
  isLoading: false,
  messages: [],
  running: null,
  question: null,
  isOutdated: false,
  problem: null,
}

export type ChatAction =
  | { type: 'loading' }
  | { type: 'loaded'; conversation: Conversation; problem?: Problem }
  | { type: 'cleared'; problem?: Problem }
  | { type: 'sent'; id: string; text: string }
  | { type: 'followed'; id: string }
  | { type: 'connected' }
  | { type: 'reconnecting' }
  | { type: 'event'; event: TurnEvent }
  | { type: 'replied'; reply: ChatReply; text: string; now: number }
  | { type: 'stopped'; problem: Problem }
  | { type: 'taken_back'; problem: Problem | null }
  | { type: 'outdated' }

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'loading':
      return { ...EMPTY, isLoading: true }
    case 'cleared':
      return { ...EMPTY, problem: action.problem ?? null }
    case 'loaded': {
      const { messages, question } = action.conversation
      return {
        ...EMPTY,
        question,
        problem: action.problem ?? null,
        messages: messages.map(({ role, text, results = null }, index) => ({
          ...newMessage(`old-${index}`, role, text),
          results,
          // The question is always the last thing that Genie said.
          question: index === messages.length - 1 ? question : null,
        })),
      }
    }
    case 'sent':
      return follow(
        { ...state, messages: [...state.messages, newMessage(`${action.id}-user`, 'user', action.text)] },
        action.id,
      )
    case 'followed':
      return follow(state, action.id)
    case 'connected':
      return { ...state, running: state.running && { ...state.running, isReconnecting: false } }
    case 'reconnecting':
      return { ...state, running: state.running && { ...state.running, isReconnecting: true } }
    case 'event':
      return applyEvent(state, action.event)
    case 'replied': {
      const { reply, text, now } = action
      const isUnavailable = reply.status === 'model_unavailable'
      return {
        ...updateAnswer(state, () => ({
          text: reply.reply,
          question: reply.question,
          status: reply.status,
          results: reply.results ?? null,
        })),
        running: null,
        question: reply.question,
        problem: isUnavailable
          ? {
              kind: 'model_unavailable',
              until: now + (reply.retry_after ?? 0) * 1000,
              text,
              mayHaveChanged: mayHaveChangedCart(state.messages.at(-1)?.steps ?? []),
            }
          : null,
      }
    }
    case 'stopped':
      return { ...dropEmptyAnswer(state), running: null, problem: action.problem }
    case 'taken_back': {
      const id = state.running?.id
      const messages = state.messages.filter(
        (message) => message.id !== id && message.id !== `${id}-user`,
      )
      return {
        ...state,
        messages,
        running: null,
        // The server did not read the message, so it still waits for the same answer.
        question: messages.at(-1)?.question ?? null,
        problem: action.problem,
      }
    }
    case 'outdated':
      return state.question?.action === 'order' ? { ...state, isOutdated: true } : state
  }
}

function newMessage(id: string, role: ChatMessage['role'], text: string): ChatMessage {
  return { id, role, text, steps: [], question: null, status: null, results: null }
}

function follow(state: ChatState, id: string): ChatState {
  // After a lost connection, the steps that are already known stay visible.
  const known = state.messages.find((message) => message.id === id)
  const messages = state.messages.filter((message) => message !== known)
  return {
    ...state,
    isLoading: false,
    messages: [...messages, known ?? newMessage(id, 'assistant', '')],
    running: { id, phase: 'contacting', isReconnecting: false },
    // The new message answers or drops the question.
    question: null,
    isOutdated: false,
    problem: null,
  }
}

function applyEvent(state: ChatState, event: TurnEvent): ChatState {
  const phase = event.event === 'thinking' ? 'thinking' : 'working'
  const next = { ...state, running: state.running && { ...state.running, phase } } as ChatState
  if (event.event !== 'tool_started' && event.event !== 'tool_finished') return next
  const isDone = event.event === 'tool_finished'
  const { step, tool } = event.data
  const { code = null, detail = null } = event.event === 'tool_finished' ? event.data : {}
  return updateAnswer(next, ({ steps }) => {
    // After a lost connection, the server repeats every event. A known result stays.
    if (!isDone && steps[step]?.isDone) return {}
    return { steps: [...steps.slice(0, step), { tool, isDone, code, detail }, ...steps.slice(step + 1)] }
  })
}

/** Only a refusal is a proof that the cart is still the same. */
function mayHaveChangedCart(steps: Step[]): boolean {
  return steps.some(
    ({ tool, isDone, code }) =>
      tool === 'add_to_cart' && (!isDone || code === null || code === 'tool_failed'),
  )
}

function updateAnswer(
  state: ChatState,
  change: (message: ChatMessage) => Partial<ChatMessage>,
): ChatState {
  return {
    ...state,
    messages: state.messages.map((message) =>
      message.id === state.running?.id ? { ...message, ...change(message) } : message,
    ),
  }
}

function dropEmptyAnswer(state: ChatState): ChatState {
  return {
    ...state,
    messages: state.messages.filter(({ id, steps }) => id !== state.running?.id || steps.length),
  }
}
