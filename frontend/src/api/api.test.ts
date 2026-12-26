import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { getSession, signIn, signOut } from '../session/session'
import { ApiError, UnavailableError, request } from './client'
import { readEvents } from './events'

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  vi.stubEnv('VITE_API_BASE_URL', '')
  signIn({ access_token: 'token-1', expires_in: 3600 }, 'a@example.com')
})

afterEach(() => {
  signOut()
  fetchMock.mockReset()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

async function failure(): Promise<unknown> {
  return request('/cart').then(
    () => expect.unreachable(),
    (error: unknown) => error,
  )
}

test('requests carry the token', async () => {
  fetchMock.mockResolvedValue(Response.json({ version: 1 }))

  expect(await request('/cart')).toEqual({ version: 1 })

  const [url, options] = fetchMock.mock.calls[0]
  expect(url).toBe('/api/cart')
  expect(options?.headers).toMatchObject({ Authorization: 'Bearer token-1' })
})

test('a rejected token ends the session', async () => {
  fetchMock.mockResolvedValue(Response.json({ detail: 'Not logged in' }, { status: 401 }))

  expect(await failure()).toMatchObject({ status: 401 })

  expect(getSession()).toBeNull()
})

test('the session ends only after the reason was read', async () => {
  const response = Response.json({ detail: 'Not logged in' }, { status: 401 })
  const read = response.json.bind(response)
  let hadSession = false
  response.json = () => {
    hadSession = getSession() !== null
    return read()
  }
  fetchMock.mockResolvedValue(response)

  await failure()

  expect(hadSession).toBe(true)
})

test('a late answer to an old token does not end a new session', async () => {
  let answer!: (response: Response) => void
  fetchMock.mockReturnValue(new Promise((resolve) => (answer = resolve)))
  const old = failure()
  signIn({ access_token: 'token-2', expires_in: 3600 }, 'a@example.com')

  answer(Response.json({ detail: 'Not logged in' }, { status: 401 }))
  await old

  expect(getSession()?.token).toBe('token-2')
})

test('refusals keep their code and waiting time', async () => {
  const headers = { 'Retry-After': '30' }
  const body = { detail: 'Too many attempts', code: 'rate_limited' }
  fetchMock.mockResolvedValue(Response.json(body, { status: 429, headers }))

  const error = await failure()

  expect(error).toBeInstanceOf(ApiError)
  expect(error).toMatchObject({ message: body.detail, code: 'rate_limited', retryAfter: 30 })
})

test('invalid input is explained for each field', async () => {
  const detail = [{ loc: ['body', 'city'], msg: 'Value error, Unknown city' }]
  fetchMock.mockResolvedValue(Response.json({ detail }, { status: 422 }))

  expect(await failure()).toMatchObject({ fields: { city: 'Unknown city' } })
})

test.each([
  ['no connection', () => Promise.reject(new TypeError('Failed to fetch'))],
  ['the proxy without a backend', () => Promise.resolve(new Response('', { status: 502 }))],
  ['an answer that is cut off', () => Promise.resolve(new Response('{"vers'))],
])('%s means that the result is unknown', async (_, respond) => {
  fetchMock.mockImplementation(respond)

  expect(await failure()).toBeInstanceOf(UnavailableError)
})

function stream(parts: string[], isLeftOpen = false): Response {
  const encoder = new TextEncoder()
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const part of parts) controller.enqueue(encoder.encode(part))
        if (!isLeftOpen) controller.close()
      },
    }),
  )
}

async function collect(response: Response, silenceMs?: number) {
  const events = []
  for await (const event of readEvents(response, silenceMs)) events.push(event)
  return events
}

test('events are read however the network cuts them', async () => {
  const text =
    ': keepalive\r\n\r\nevent: thinking\r\ndata: {}\r\n\r\n' +
    'event: failed\ndata: {"code": null,\ndata: "detail": "₹49"}\n\n'
  const bytes = new TextEncoder().encode(text)
  const expected = [
    { event: 'thinking', data: {} },
    { event: 'failed', data: { code: null, detail: '₹49' } },
  ]

  for (const size of [1, 2, 7, bytes.length]) {
    const body = new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size))
        controller.close()
      },
    })
    expect(await collect(new Response(body)), `parts of ${size} bytes`).toEqual(expected)
  }
})

test('an event that is cut off is not used', async () => {
  expect(await collect(stream(['event: thinking\ndata: {}']))).toEqual([])
})

test('a silent connection counts as lost', async () => {
  const response = stream(['event: thinking\ndata: {}\n\n'], true)

  await expect(collect(response, 20)).rejects.toBeInstanceOf(UnavailableError)
})
