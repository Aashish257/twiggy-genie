import { useCallback, useEffect, useReducer, useRef } from 'react'
import { ApiError, UnavailableError, errorText, request, send } from '../api/client'
import { readEvents } from '../api/events'
import type { Conversation } from '../api/types'
import { read, write } from '../session/storage'
import { EMPTY, chatReducer } from './state'
import type { ChatState, Input } from './state'

const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000]
const REVIEW_TEXT = 'Review my order'
const CHANGES_CART = new Set(['add_to_cart', 'place_order'])

interface Options {
  /** Genie may have changed the cart. */
  onCartChange: () => void
  /** The message was not accepted, so the user should get it back. */
  onReturn: (text: string) => void
}

export interface Chat extends ChatState {
  send: (input: Input) => void
  /** Ask again for the answer to a message, without sending the message as a new one. */
  retry: () => void
  reload: () => void
  startNew: () => void
  markOutdated: () => void
}

export function useChat({ onCartChange, onReturn }: Options): Chat {
  const [state, dispatch] = useReducer(chatReducer, { ...EMPTY, isLoading: true })
  // Leaving the page stops listening. The backend still finishes the answer.
  const listening = useRef(new AbortController())

  const run = useCallback(
    async (id: string, input: Input | null, signal: AbortSignal) => {
      const text = input === null ? '' : 'message' in input ? input.message : REVIEW_TEXT
      // Once a message may have arrived, only its answer is requested. It is never sent
      // again without the user, and even then under the same ID.
      let isSent = input === null
      let attempt = 0
      while (true) {
        try {
          const response = isSent
            ? await send(`/chat/turns/${id}`, { signal })
            : await send('/chat/stream', {
                method: 'POST',
                body: { ...input, message_id: id, conversation_id: read('conversation') },
                signal,
              })
          isSent = true
          dispatch({ type: 'connected' })
          for await (const event of readEvents(response)) {
            signal.throwIfAborted()
            attempt = 0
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
          dispatch(
            input
              ? { type: 'stopped', problem: { kind: 'not_delivered', id, input } }
              : { type: 'cleared', problem: { kind: 'conversation_lost' } },
          )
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

  const load = useCallback(
    async (signal: AbortSignal) => {
      dispatch({ type: 'loading' })
      try {
        const turnId = read('turn')
        if (!read('conversation') && turnId) {
          // The connection was lost before the browser learned the ID of the conversation.
          const response = await send(`/chat/turns/${turnId}`, { signal })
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
        dispatch({ type: 'loaded', conversation })
        const running = conversation.running_message_id
        write('turn', running)
        if (running) {
          dispatch({ type: 'followed', id: running })
          await run(running, null, signal)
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
    [run],
  )

  const restart = useCallback(() => {
    listening.current.abort()
    listening.current = new AbortController()
    return listening.current.signal
  }, [])

  useEffect(() => {
    void load(restart())
    return () => listening.current.abort()
  }, [load, restart])

  return {
    ...state,
    send(input) {
      const id = newId()
      write('turn', id)
      dispatch({ type: 'sent', id, text: 'message' in input ? input.message : REVIEW_TEXT })
      void run(id, input, listening.current.signal)
    },
    retry() {
      const { problem } = state
      if (problem?.kind !== 'not_delivered' && problem?.kind !== 'disconnected') return
      dispatch({ type: 'followed', id: problem.id })
      const input = problem.kind === 'not_delivered' ? problem.input : null
      void run(problem.id, input, listening.current.signal)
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

/** crypto.randomUUID exists only on HTTPS and localhost, but phones may use another address. */
function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
}
