import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { ChatReply, Question } from '../api/types'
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

/** A connection that the test keeps open. */
function connection() {
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (value) => void (controller = value) })
  return {
    response: new Response(body),
    push: ({ event, data }: { event: string; data: object }) =>
      controller.enqueue(
        new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`),
      ),
    cut: () => controller.error(new TypeError('network error')),
  }
}

const THINKING = { event: 'thinking', data: {} }
const SEARCHING = { event: 'tool_started', data: { step: 0, tool: 'search_restaurants' } }
const FOUND = {
  event: 'tool_finished',
  data: { step: 0, tool: 'search_restaurants', code: null, detail: '3 restaurants' },
}

test('each event is shown when it arrives, and nothing before', async () => {
  const { result } = await openChat()
  const live = connection()
  fetchMock.mockResolvedValueOnce(live.response)

  act(() => result.current.send({ message: 'Hi' }))
  expect(result.current.running?.phase).toBe('contacting')
  live.push(STARTED)
  await waitFor(() => expect(result.current.running?.phase).toBe('working'))
  live.push(THINKING)
  await waitFor(() => expect(result.current.running?.phase).toBe('thinking'))
  expect(result.current.messages[1].steps).toEqual([])
  live.push(SEARCHING)
  await waitFor(() => expect(result.current.messages[1].steps[0]?.isDone).toBe(false))
  live.push(FOUND)
  await waitFor(() => expect(result.current.messages[1].steps[0].detail).toBe('3 restaurants'))
  expect(result.current.messages[1].text).toBe('')
  live.push({ event: 'reply', data: REPLY })
  await waitFor(() => expect(result.current.running).toBeNull())
  expect(result.current.messages[1]).toMatchObject({ text: 'Hello!', status: 'answered' })
})

test('known steps stay while the connection is repaired, and are not repeated', async () => {
  const { result } = await openChat()
  const second = connection()
  fetchMock
    .mockResolvedValueOnce(events(STARTED, SEARCHING, FOUND))
    .mockResolvedValueOnce(second.response)

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.running?.isReconnecting).toBe(true))
  expect(result.current.messages[1].steps).toHaveLength(1)
  await waitFor(() => expect(result.current.running?.isReconnecting).toBe(false), { timeout: 3000 })
  second.push(STARTED)
  second.push(SEARCHING)
  await waitFor(() => expect(result.current.running?.phase).toBe('working'))
  expect(result.current.messages[1].steps).toMatchObject([{ isDone: true }])
  second.push(FOUND)
  second.push({ event: 'reply', data: REPLY })
  await waitFor(() => expect(result.current.running).toBeNull())
  expect(result.current.messages[1].steps).toHaveLength(1)
})

test('a second message is not sent while Genie is answering', async () => {
  const { result } = await openChat()
  const live = connection()
  fetchMock.mockResolvedValueOnce(live.response)

  act(() => {
    result.current.send({ message: 'Hi' })
    result.current.send({ message: 'Hi' })
  })
  live.push(STARTED)
  await waitFor(() => expect(result.current.running?.phase).toBe('working'))

  expect(requests()).toEqual(['POST /api/chat/stream'])
  expect(result.current.messages).toHaveLength(2)
})

describe('with a clock', () => {
  beforeEach(() => void vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(() => void vi.useRealTimers())

  test('a connection that always breaks at the same place is given up', async () => {
    const { result } = await openChat()
    fetchMock.mockImplementation(() => Promise.resolve(events(STARTED, SEARCHING, FOUND)))

    act(() => result.current.send({ message: 'Hi' }))
    await act(() => vi.advanceTimersByTimeAsync(60_000))

    expect(result.current.problem?.kind).toBe('disconnected')
    expect(result.current.messages[0].text).toBe('Hi')
    expect(result.current.messages[1].steps).toHaveLength(1)
    expect(requests().filter((request) => request.startsWith('POST'))).toHaveLength(1)
    expect(fetchMock).toHaveBeenCalledTimes(5)
  })

  test('a server that does not respond is asked for the answer, not sent the message again', async () => {
    const { result } = await openChat()
    fetchMock
      .mockImplementationOnce(
        (_, options) =>
          new Promise((_, reject) => {
            const signal = options!.signal!
            signal.addEventListener('abort', () => reject(signal.reason as Error))
          }),
      )
      .mockResolvedValueOnce(events(STARTED, { event: 'reply', data: REPLY }))

    act(() => result.current.send({ message: 'Hi' }))
    await act(() => vi.advanceTimersByTimeAsync(20_000))

    expect(result.current.messages[1]?.text).toBe('Hello!')
    expect(requests()[1]).toMatch(/^GET \/api\/chat\/turns\//)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  test('an open connection is not cut off when the answer takes long', async () => {
    const { result } = await openChat()
    const live = connection()
    fetchMock.mockImplementationOnce((_, options) => {
      options!.signal!.addEventListener('abort', () => live.cut())
      return Promise.resolve(live.response)
    })

    act(() => result.current.send({ message: 'Hi' }))
    await act(() => vi.advanceTimersByTimeAsync(30_000))
    live.push(STARTED)
    live.push({ event: 'reply', data: REPLY })
    await act(() => vi.advanceTimersByTimeAsync(100))

    expect(result.current.messages[1].text).toBe('Hello!')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})

test('a message that the server had started and then forgot is not offered again', async () => {
  const { result } = await openChat()
  fetchMock
    .mockResolvedValueOnce(events(STARTED, FOUND))
    .mockResolvedValueOnce(refusal(404, 'turn_not_found'))

  act(() => result.current.send({ message: 'Hi' }))
  await waitFor(() => expect(result.current.problem?.kind).toBe('conversation_lost'), {
    timeout: 3000,
  })

  expect(read('conversation')).toBeNull()
  expect(read('turn')).toBeNull()
})

test('when the language model fails, the conversation stays', async () => {
  const { result } = await openChat()
  fetchMock
    .mockResolvedValueOnce(events(STARTED, { event: 'reply', data: REPLY }))
    .mockResolvedValueOnce(
      events(STARTED, FOUND, {
        event: 'reply',
        data: { ...REPLY, status: 'model_unavailable', reply: 'Try again soon', retry_after: 3 },
      }),
    )

  act(() => result.current.send({ message: 'One' }))
  await waitFor(() => expect(result.current.messages[1]?.text).toBe('Hello!'))
  act(() => result.current.send({ message: 'Two' }))
  await waitFor(() => expect(result.current.problem?.kind).toBe('model_unavailable'))

  expect(result.current.messages.map(({ text }) => text)).toEqual([
    'One',
    'Hello!',
    'Two',
    'Try again soon',
  ])
  expect(sentBody(1).conversation_id).toBe('c-1')
  expect(read('conversation')).toBe('c-1')
})

describe('answering a question', () => {
  const FIRST: Question = {
    action: 'order',
    restaurant: 'Spice Corner',
    items: [],
    total: '2250.00',
    address: '12 Test Road',
    eta_minutes: 25,
    step: 1,
    total_steps: 2,
    expires_at: '2099-01-01T10:00:00Z',
    may_have_happened: false,
  }
  const FINAL: Question = { ...FIRST, step: 2, expires_at: '2099-01-01T10:01:00Z' }
  const conversation = (question: Question | null) =>
    Response.json({
      conversation_id: 'c-1',
      messages: [{ role: 'assistant', text: 'Please check your order.' }],
      question,
      running_message_id: null,
    })
  const replied = (question: Question | null) =>
    events(STARTED, { event: 'reply', data: { ...REPLY, question } })
  const posts = () => requests().filter((request) => request.startsWith('POST'))

  async function openQuestion(question: Question) {
    write('conversation', 'c-1')
    fetchMock.mockResolvedValueOnce(conversation(question))
    return openChat()
  }

  test('two quick clicks send one approval, and the final one waits for the user', async () => {
    const { result } = await openQuestion(FIRST)
    fetchMock.mockResolvedValueOnce(conversation(FIRST)).mockResolvedValueOnce(replied(FINAL))

    act(() => {
      result.current.send({ answer: 'Yes' })
      result.current.send({ answer: 'Yes' })
    })
    expect(result.current.question).toBeNull()
    await waitFor(() => expect(result.current.question).toEqual(FINAL))
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(posts()).toHaveLength(1)
    expect(sentBody(2)).toMatchObject({ message: 'Yes', conversation_id: 'c-1' })
    expect(sentBody(2)).not.toHaveProperty('answer')
  })

  test.each([{ answer: 'Yes' as const }, { message: 'yes' }])(
    'an old first question cannot give the final approval: %j',
    async (input) => {
      const { result } = await openQuestion(FIRST)
      // Another tab has given the first approval.
      fetchMock.mockResolvedValueOnce(conversation(FINAL)).mockResolvedValueOnce(conversation(FINAL))

      act(() => result.current.send(input))
      await waitFor(() => expect(result.current.question).toEqual(FINAL))

      expect(posts()).toEqual([])
      expect(result.current.problem).toMatchObject({ text: expect.stringContaining('moved on') })
      expect(read('turn')).toBeNull()
      // Only what the user has written comes back.
      if ('message' in input) expect(onReturn).toHaveBeenCalledExactlyOnceWith('yes')
      else expect(onReturn).not.toHaveBeenCalled()
    },
  )

  test('a new preview of the same order is another question', async () => {
    const { result } = await openQuestion(FIRST)
    const other = { ...FIRST, expires_at: '2099-01-01T10:00:30Z' }
    fetchMock.mockResolvedValueOnce(conversation(other)).mockResolvedValueOnce(conversation(other))

    act(() => result.current.send({ answer: 'Yes' }))
    await waitFor(() => expect(result.current.question).toEqual(other))

    expect(posts()).toEqual([])
  })

  test('without a connection, nothing is approved and the question stays', async () => {
    const { result } = await openQuestion(FINAL)
    fetchMock
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(conversation(FINAL))

    act(() => result.current.send({ answer: 'Yes' }))
    await waitFor(() => expect(result.current.question).toEqual(FINAL))

    expect(posts()).toEqual([])
    expect(result.current.problem).toMatchObject({
      text: expect.stringContaining('Nothing was approved'),
    })
  })

  test('a refused approval keeps its question, and leaves no "Yes" to send by mistake', async () => {
    const { result } = await openQuestion(FINAL)
    fetchMock
      .mockResolvedValueOnce(conversation(FINAL))
      .mockResolvedValueOnce(refusal(429, null, { 'Retry-After': '30' }))

    act(() => result.current.send({ answer: 'Yes' }))
    await waitFor(() => expect(result.current.problem?.kind).toBe('rate_limited'))

    expect(result.current.question).toEqual(FINAL)
    expect(onReturn).not.toHaveBeenCalled()
  })

  test('sending an undelivered approval again checks the question first', async () => {
    const { result } = await openQuestion(FIRST)
    fetchMock
      .mockResolvedValueOnce(conversation(FIRST))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(refusal(404, 'turn_not_found'))
    act(() => result.current.send({ answer: 'Yes' }))
    await waitFor(() => expect(result.current.problem?.kind).toBe('not_delivered'), {
      timeout: 3000,
    })
    fetchMock.mockResolvedValueOnce(conversation(FINAL)).mockResolvedValueOnce(conversation(FINAL))

    act(() => result.current.retry())
    await waitFor(() => expect(result.current.question).toEqual(FINAL))

    expect(posts()).toHaveLength(1)
  })
})

describe('trying again after the language model failed', () => {
  const unavailable = (...steps: object[]) =>
    events(STARTED, ...steps, {
      event: 'reply',
      data: { ...REPLY, status: 'model_unavailable', reply: 'Try again soon', retry_after: 0 },
    })
  const conversation = (question: Question | null = null) =>
    Response.json({ conversation_id: 'c-1', messages: [], question, running_message_id: null })
  const posts = () => requests().filter((request) => request.startsWith('POST'))
  const added = (code: string | null) => ({
    event: 'tool_finished',
    data: { step: 0, tool: 'add_to_cart', code, detail: null },
  })

  async function openFailed(...steps: object[]) {
    const chat = await openChat()
    fetchMock.mockResolvedValueOnce(unavailable(...steps))
    act(() => chat.result.current.send({ message: 'Two noodles' }))
    await waitFor(() => expect(chat.result.current.problem?.kind).toBe('model_unavailable'))
    return chat
  }

  test('the message is sent once more, after looking at the conversation', async () => {
    const { result } = await openFailed(added('over_budget'))
    fetchMock
      .mockResolvedValueOnce(conversation())
      .mockResolvedValueOnce(events(STARTED, { event: 'reply', data: REPLY }))

    act(() => {
      result.current.retry()
      result.current.retry()
    })
    await waitFor(() => expect(result.current.messages.at(-1)?.text).toBe('Hello!'))

    expect(posts()).toHaveLength(2)
    expect(requests().at(-2)).toBe('GET /api/chat/c-1')
    expect(sentBody(2)).toMatchObject({ message: 'Two noodles', conversation_id: 'c-1' })
    expect(sentBody(2).message_id).not.toBe(sentBody(0).message_id)
  })

  // Without a result, or with a lost one, the cart may have changed too.
  test.each([null, 'tool_failed'])('a changed cart is never changed twice: %s', async (code) => {
    const { result } = await openFailed(added(code))
    expect(result.current.problem).toMatchObject({ mayHaveChanged: true })

    act(() => result.current.retry())
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(posts()).toHaveLength(1)
  })

  test('it cannot approve what another tab is asked now', async () => {
    const { result } = await openFailed()
    const question = { action: 'order', step: 1, total_steps: 1, items: [] } as unknown as Question
    fetchMock.mockResolvedValueOnce(conversation(question)).mockResolvedValueOnce(conversation(question))

    act(() => result.current.retry())
    await waitFor(() => expect(result.current.question).toEqual(question))

    expect(posts()).toHaveLength(1)
    expect(onReturn).toHaveBeenCalledWith('Two noodles')
  })
})
