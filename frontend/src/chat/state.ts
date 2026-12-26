import type { ChatReply, Conversation, Question, TurnEvent } from '../api/types'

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
}

/** Why the last message could not be answered, and what the user can do about it. */
export type Problem =
  | { kind: 'rate_limited'; until: number }
  | { kind: 'model_unavailable'; until: number; text: string }
  | { kind: 'not_delivered'; id: string; input: Input }
  | { kind: 'disconnected'; id: string }
  | { kind: 'conversation_full' }
  | { kind: 'conversation_lost' }
  | { kind: 'unreachable' }
  | { kind: 'other'; text: string }

export type Input = { message: string } | { action: 'review_order' }

export interface ChatState {
  isLoading: boolean
  messages: ChatMessage[]
  /** The message that Genie is answering. */
  running: { id: string; isThinking: boolean; isReconnecting: boolean } | null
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
  | { type: 'loaded'; conversation: Conversation }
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
        messages: messages.map(({ role, text }, index) => ({
          ...newMessage(`old-${index}`, role, text),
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
      // Everything is sent again after a lost connection, so start again too.
      return updateAnswer(
        { ...state, running: state.running && { ...state.running, isReconnecting: false } },
        () => ({ steps: [] }),
      )
    case 'reconnecting':
      return { ...state, running: state.running && { ...state.running, isReconnecting: true } }
    case 'event':
      return applyEvent(state, action.event)
    case 'replied': {
      const { reply, text, now } = action
      const isUnavailable = reply.status === 'model_unavailable'
      return {
        ...updateAnswer(state, () => ({ text: reply.reply, question: reply.question })),
        running: null,
        question: reply.question,
        problem: isUnavailable
          ? { kind: 'model_unavailable', until: now + (reply.retry_after ?? 0) * 1000, text }
          : null,
      }
    }
    case 'stopped':
      return { ...dropEmptyAnswer(state), running: null, problem: action.problem }
    case 'taken_back': {
      const id = state.running?.id
      return {
        ...state,
        messages: state.messages.filter((message) => message.id !== id && message.id !== `${id}-user`),
        running: null,
        problem: action.problem,
      }
    }
    case 'outdated':
      return state.question?.action === 'order' ? { ...state, isOutdated: true } : state
  }
}

function newMessage(id: string, role: ChatMessage['role'], text: string): ChatMessage {
  return { id, role, text, steps: [], question: null }
}

function follow(state: ChatState, id: string): ChatState {
  const messages = state.messages.filter((message) => message.id !== id)
  return {
    ...state,
    isLoading: false,
    messages: [...messages, newMessage(id, 'assistant', '')],
    running: { id, isThinking: true, isReconnecting: false },
    // The new message answers or drops the question.
    question: null,
    isOutdated: false,
    problem: null,
  }
}

function applyEvent(state: ChatState, event: TurnEvent): ChatState {
  const running = state.running
  if (event.event === 'thinking') {
    return { ...state, running: running && { ...running, isThinking: true } }
  }
  if (event.event !== 'tool_started' && event.event !== 'tool_finished') return state
  const isDone = event.event === 'tool_finished'
  const { step, tool } = event.data
  const { code = null, detail = null } = event.event === 'tool_finished' ? event.data : {}
  return {
    ...updateAnswer(state, ({ steps }) => ({
      steps: [...steps.slice(0, step), { tool, isDone, code, detail }],
    })),
    running: running && { ...running, isThinking: false },
  }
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
