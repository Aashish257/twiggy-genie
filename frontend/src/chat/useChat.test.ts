import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { ChatReply } from '../api/types'
import { signIn, signOut } from '../session/session'
import { read, write } from '../session/storage'
import { useChat } from './useChat'

const REPLY: ChatReply = {
  conversation_id: 'c-1',
  status: 'answered',
  reply: 'Hello!',
  question: null,
  retry_after: null,
}
const STARTED = { event: 'started', data: { conversation_id: 'c-1', message_id: 'm-1' } }
const STEP = {
  event: 'tool_finished',
  data: { step: 0, tool: 'add_to_cart', code: null, detail: null },
}

const fetchMock = vi.fn<typeof fetch>()
const onCartChange = vi.fn()
const onReturn = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  vi.stubEnv('VITE_API_BASE_URL', '')
  signIn({ access_token: 'token-1', expires_in: 3600 }, 'a@example.com')
})

afterEach(() => {
  cleanup()
  signOut()
  vi.resetAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

const events = (...all: object[]) =>
  new Response(
    all
      .map((item) => item as { event: string; data: object })
      .map(({ event, data }) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
      .join(''),
  )

const refusal = (status: number, code: string | null, headers = {}) =>
  Response.json({ detail: 'Refused', code }, { status, headers })

const requests = () =>
  fetchMock.mock.calls.map(([url, options]) => `${options?.method} ${url as string}`)

const sentBody = (call: number) =>
  JSON.parse(fetchMock.mock.calls[call][1]?.body as string) as Record<string, unknown>

async function openChat() {
  const hook = renderHook(() => useChat({ onCartChange, onReturn }))
  await waitFor(() => expect(hook.result.current.isLoading).toBe(false))
  return hook
}

test('a lost connection asks for the answer, and never sends the message twice', async () => {
  const { result } = await openChat()
  fetchMock
    .mockResolvedValueOnce(events(STARTED, STEP)) // It ends before the answer.
    .mockResolvedValueOnce(events(STARTED, STEP, { event: 'reply', data: REPLY }))

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.messages[1]?.text).toBe('Hello!'), { timeout: 3000 })

  const id = sentBody(0).message_id as string
  expect(requests()).toEqual(['POST /api/chat/stream', `GET /api/chat/turns/${id}`])
  expect(result.current.messages).toHaveLength(2)
  expect(result.current.messages[1].steps).toHaveLength(1)
  expect(read('conversation')).toBe('c-1')
  expect(read('turn')).toBeNull()
  expect(onCartChange).toHaveBeenCalled()
})

test('a message that never arrived is sent again only by the user, with the same ID', async () => {
  const { result } = await openChat()
  fetchMock
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(refusal(404, 'turn_not_found'))
    .mockResolvedValueOnce(events(STARTED, { event: 'reply', data: REPLY }))

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.problem?.kind).toBe('not_delivered'), { timeout: 3000 })
  expect(fetchMock).toHaveBeenCalledTimes(2)

  act(() => result.current.retry())
  await waitFor(() => expect(result.current.messages[1]?.text).toBe('Hello!'))

  expect(sentBody(2)).toEqual(sentBody(0))
})

test('with too many messages, the text goes back to the user', async () => {
  const { result } = await openChat()
  fetchMock.mockResolvedValueOnce(refusal(429, null, { 'Retry-After': '30' }))

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.problem?.kind).toBe('rate_limited'))

  expect(onReturn).toHaveBeenCalledWith('Hi')
  expect(result.current.messages).toEqual([])
})

test('when the session has ended, the message is kept as a draft', async () => {
  const { result, unmount } = await openChat()
  fetchMock.mockImplementationOnce(async () => {
    unmount() // The page closes as soon as the session ends.
    return refusal(401, null)
  })

  act(() => result.current.send({ message: 'Hi' }))

  await waitFor(() => expect(read('draft')).toBe('Hi'))
  expect(read('turn')).toBeNull()
})

test('after logging out, nothing is kept', async () => {
  const { result, unmount } = await openChat()
  fetchMock.mockImplementationOnce(async () => {
    signOut()
    unmount()
    return refusal(401, null)
  })

  act(() => result.current.send({ message: 'Hi' }))
  await new Promise((resolve) => setTimeout(resolve, 50))

  expect(sessionStorage).toHaveLength(0)
})

test('a server error does not suggest sending the message again', async () => {
  const { result } = await openChat()
  const failed = { event: 'failed', data: { code: null, detail: 'Something broke' } }
  fetchMock.mockResolvedValueOnce(events(STARTED, STEP, failed))

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.problem?.kind).toBe('other'))

  expect(onReturn).not.toHaveBeenCalled()
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

test('a reload continues with the answer that is still running', async () => {
  write('conversation', 'c-1')
  fetchMock
    .mockResolvedValueOnce(
      Response.json({
        conversation_id: 'c-1',
        messages: [{ role: 'user', text: 'Hi' }],
        question: null,
        running_message_id: 'm-1',
      }),
    )
    .mockResolvedValueOnce(events(STARTED, { event: 'reply', data: REPLY }))

  const { result } = await openChat()
  await waitFor(() => expect(result.current.messages[1]?.text).toBe('Hello!'))

  expect(requests()).toEqual(['GET /api/chat/c-1', 'GET /api/chat/turns/m-1'])
})

test('a conversation that the server has forgotten starts empty', async () => {
  write('conversation', 'c-1')
  fetchMock.mockResolvedValueOnce(refusal(404, 'conversation_not_found'))

  const { result } = await openChat()

  expect(result.current.problem?.kind).toBe('conversation_lost')
  expect(read('conversation')).toBeNull()
})
