import { useCallback, useEffect, useReducer, useRef } from 'react'
import { ApiError, UnavailableError, errorText, openStream, request } from '../api/client'
import { readEvents } from '../api/events'
import type { Conversation, Question } from '../api/types'
import { read, write } from '../session/storage'
import { EMPTY, chatReducer } from './state'
import type { ChatState, Input, Problem } from './state'

const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000]
const REVIEW_TEXT = 'Review my order'
const NOT_SENT: Problem = {
  kind: 'other',
  text: 'Genie could not be reached, so your answer was not sent. Nothing was approved.',
}
const NOT_REPEATED: Problem = {
  kind: 'other',
  text: 'Genie could not be reached, so your message was not sent again.',
}
const MOVED_ON: Problem = {
  kind: 'other',
  text:
    'This conversation has moved on, for example in another tab, so your answer was not sent.' +
    ' Check what Genie asks now.',
}
const CHANGES_CART = new Set(['add_to_cart', 'place_order'])

interface Options {
  /** Genie may have changed the cart. */
  onCartChange: () => void
  /** The message was not accepted, so the user should get it back. */
  onReturn: (text: string) => void
}

export interface Chat extends ChatState {
  send: (input: Input) => void
  /**
   * Ask again for the answer to a message. It is sent as a new one only after the language model
   * failed, and never if Genie may already have changed the cart for it.
   */
  retry: () => void
  reload: () => void
  startNew: () => void
  markOutdated: () => void
}

export function useChat({ onCartChange, onReturn }: Options): Chat {
  const [state, dispatch] = useReducer(chatReducer, { ...EMPTY, isLoading: true })
  // Leaving the page stops listening. The backend still finishes the answer.
  const listening = useRef(new AbortController())
  // Set at once, unlike the state, so that two quick clicks cannot send two messages.
  const isAnswering = useRef(false)

  const run = useCallback(
    async (id: string, input: Input | null, signal: AbortSignal) => {
      const text = input === null ? '' : textOf(input)
      // Once a message may have arrived, only its answer is requested. It is never sent
      // again without the user, and even then under the same ID.
      let isSent = input === null
      let attempt = 0
      let known = 0 // How many events have arrived, over all connections.
      while (true) {
        try {
          const response = isSent
            ? await openStream(`/chat/turns/${id}`, { signal })
            : await openStream('/chat/stream', {
                method: 'POST',
                body: { ...(input && toBody(input)), message_id: id, conversation_id: read('conversation') },
                signal,
              })
          isSent = true
          dispatch({ type: 'connected' })
          let received = 0
          for await (const event of readEvents(response)) {
            signal.throwIfAborted()
            // Repeated events are no progress. Otherwise, a connection that always breaks at
            // the same place would be tried forever.
            if (++received > known) {
              known = received
              attempt = 0
            }
            if (event.event === 'started') write('conversation', event.data.conversation_id)
            if (event.event === 'reply') {
              write('turn', null)
              dispatch({ type: 'replied', reply: event.data, text, now: Date.now() })
              onCartChange()
              return
            }
            if (event.event === 'failed') {
              write('turn', null)
              throw new ApiError(500, event.data.detail, event.data.code)
            }
            dispatch({ type: 'event', event })
            if (event.event === 'tool_finished' && CHANGES_CART.has(event.data.tool)) {
              onCartChange()
            }
          }
          throw new UnavailableError() // It ended without an answer.
        } catch (error) {
          if (!isSent && error instanceof ApiError && error.status === 401) {
            // The session has ended and this page is already closed, so only the storage can
            // keep the message. Without an email the user has logged out, and wants nothing kept.
            write('turn', null)
            if (input && 'message' in input && read('email')) write('draft', text)
            return
          }
          if (signal.aborted) return
          if (error instanceof UnavailableError) {
            isSent = true
            if (attempt === RETRY_DELAYS_MS.length) {
              dispatch({ type: 'stopped', problem: { kind: 'disconnected', id } })
              return
            }
            dispatch({ type: 'reconnecting' })
            await new Promise((resolve) => setTimeout(resolve, RETRY_DELAYS_MS[attempt++]))
            if (signal.aborted) return
            continue
          }
          handleRefusal(error, id, input, text)
          return
        }
      }

      function handleRefusal(error: unknown, id: string, input: Input | null, text: string) {
        const code = error instanceof ApiError ? error.code : null
        const status = error instanceof ApiError ? error.status : 0
        if (code === 'turn_not_found') {
          if (input && known === 0) {
            dispatch({ type: 'stopped', problem: { kind: 'not_delivered', id, input } })
            return
          }
          // The server had started on it, so it has restarted and forgotten everything.
          write('turn', null)
          write('conversation', null)
          dispatch({ type: 'cleared', problem: { kind: 'conversation_lost' } })
          onCartChange()
          return
        }
        write('turn', null)
        if (code === 'conversation_not_found') {
          write('conversation', null)
          dispatch({ type: 'cleared', problem: { kind: 'conversation_lost' } })
        } else if (code === 'conversation_full') {
          dispatch({ type: 'taken_back', problem: { kind: 'conversation_full' } })
        } else if (status === 429) {
          const seconds = (error as ApiError).retryAfter ?? 60
          const until = Date.now() + seconds * 1000
          dispatch({ type: 'taken_back', problem: { kind: 'rate_limited', until } })
        } else if (status === 500) {
          dispatch({
            type: 'stopped',
            problem: { kind: 'other', text: `${errorText(error)}. Check your cart and orders.` },
          })
          onCartChange()
          return // It may have done something, so do not suggest sending it again.
        } else {
          dispatch({ type: 'taken_back', problem: { kind: 'other', text: errorText(error) } })
        }
        if (input && 'message' in input) onReturn(text)
      }
    },
    [onCartChange, onReturn],
  )

  /** Follow one message at a time. */
  const answer = useCallback(
    async (id: string, input: Input | null, signal: AbortSignal) => {
      isAnswering.current = true
      try {
        await run(id, input, signal)
      } finally {
        // After an abort, another message may already be running.
        if (!signal.aborted) isAnswering.current = false
      }
    },
    [run],
  )

  const load = useCallback(
    async (signal: AbortSignal, problem?: Problem) => {
      dispatch({ type: 'loading' })
      try {
        const turnId = read('turn')
        if (!read('conversation') && turnId) {
          // The connection was lost before the browser learned the ID of the conversation.
          const response = await openStream(`/chat/turns/${turnId}`, { signal })
          for await (const event of readEvents(response)) {
            if (event.event === 'started') write('conversation', event.data.conversation_id)
            break
          }
        }
        const id = read('conversation')
        if (!id) {
          dispatch({ type: 'cleared' })
          return
        }
        const conversation = await request<Conversation>(`/chat/${id}`, { signal })
        if (signal.aborted) return
        dispatch({ type: 'loaded', conversation, problem })
        const running = conversation.running_message_id
        write('turn', running)
        if (running) {
          dispatch({ type: 'followed', id: running })
          await answer(running, null, signal)
        }
      } catch (error) {
        if (signal.aborted) return
        if (error instanceof ApiError && error.status === 404) {
          const isKnown = read('conversation') !== null
          write('conversation', null)
          write('turn', null)
          dispatch({
            type: 'cleared',
            problem: isKnown ? { kind: 'conversation_lost' } : undefined,
          })
        } else {
          dispatch({ type: 'cleared', problem: { kind: 'unreachable' } })
        }
      }
    },
    [answer],
  )

  /**
   * Send a message. If it can answer a question, then only while the server still asks what is
   * shown here: it takes a "yes" for whatever it asks now, and if another tab has given the first
   * approval of an expensive order, that would be the final one. A repeated message is always
   * checked, because it was written for an earlier state of the conversation.
   */
  const deliver = useCallback(
    async (
      id: string,
      input: Input,
      shown: Question | null,
      signal: AbortSignal,
      isRepeated = false,
    ) => {
      isAnswering.current = true
      if ((shown || isRepeated) && !('action' in input)) {
        let problem: Problem | null = null
        try {
          const conversation = await request<Conversation>(`/chat/${read('conversation')}`, {
            signal,
          })
          if (!isSameQuestion(shown, conversation.question)) problem = MOVED_ON
        } catch (error) {
          if (error instanceof ApiError && error.status === 401) {
            // The session has ended, as in run.
            write('turn', null)
            if ('message' in input && read('email')) write('draft', input.message)
            return
          }
          problem = isRepeated ? NOT_REPEATED : NOT_SENT
        }
        if (signal.aborted) return
        if (problem) {
          write('turn', null)
          if ('message' in input) onReturn(input.message)
          onCartChange()
          isAnswering.current = false
          await load(signal, problem)
          return
        }
      }
      await answer(id, input, signal)
    },
    [answer, load, onCartChange, onReturn],
  )

  const restart = useCallback(() => {
    listening.current.abort()
    listening.current = new AbortController()
    isAnswering.current = false
    return listening.current.signal
  }, [])

  useEffect(() => {
    void load(restart())
    return () => listening.current.abort()
  }, [load, restart])

  function start(input: Input, isRepeated = false) {
    if (isAnswering.current) return
    const id = newId()
    write('turn', id)
    dispatch({ type: 'sent', id, text: textOf(input) })
    void deliver(id, input, state.question, listening.current.signal, isRepeated)
  }

  return {
    ...state,
    send: (input) => start(input),
    retry() {
      const { problem } = state
      if (problem?.kind === 'model_unavailable') {
        if (!problem.mayHaveChanged) start({ message: problem.text }, true)
        return
      }
      if (problem?.kind !== 'not_delivered' && problem?.kind !== 'disconnected') return
      if (isAnswering.current) return
      dispatch({ type: 'followed', id: problem.id })
      const { signal } = listening.current
      if (problem.kind === 'disconnected') {
        void answer(problem.id, null, signal)
      } else {
        // Before the user's own message comes what it answers.
        const shown = state.messages.at(-2)?.question ?? null
        void deliver(problem.id, problem.input, shown, signal)
      }
    },
    reload: () => void load(restart()),
    startNew() {
      write('conversation', null)
      write('turn', null)
      restart()
      dispatch({ type: 'cleared' })
    },
    markOutdated: () => dispatch({ type: 'outdated' }),
  }
}

function textOf(input: Input): string {
  if ('message' in input) return input.message
  return 'answer' in input ? input.answer : REVIEW_TEXT
}

const toBody = (input: Input) => ('answer' in input ? { message: input.answer } : input)

/** The ID of a confirmation never leaves the server, but each one expires at its own time. */
const isSameQuestion = (shown: Question | null, current: Question | null) =>
  JSON.stringify(shown) === JSON.stringify(current)

/** crypto.randomUUID exists only on HTTPS and localhost, but phones may use another address. */
function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
}
