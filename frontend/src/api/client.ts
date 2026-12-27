import { endSession, getSession } from '../session/session'

const TIMEOUT_MS = 15_000

/** How far the clock of this device is ahead of the server's. */
let clockDifference = 0

/** The moment on the clock of this device, which may be wrong, for a time from the server. */
export const toLocalTime = (time: string) => Date.parse(time) + clockDifference

/** The backend refused the request and said why. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly code: string | null = null,
    /** Seconds to wait, after too many attempts. */
    readonly retryAfter: number | null = null,
    /** What is wrong with each field of a form. */
    readonly fields: Record<string, string> = {},
  ) {
    super(message)
  }
}

/** There was no usable answer, so it is not known whether the request had an effect. */
export class UnavailableError extends Error {
  constructor() {
    super('Twiggy Genie cannot be reached right now. Check your connection and try again.')
  }
}

interface Options {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  body?: object
  signal?: AbortSignal
}

export async function request<T>(path: string, options: Options = {}): Promise<T> {
  const timeout = AbortSignal.timeout(TIMEOUT_MS)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
  const response = await send(path, { ...options, signal })
  try {
    return (await response.json()) as T
  } catch (error) {
    options.signal?.throwIfAborted()
    throw error instanceof ApiError ? error : new UnavailableError()
  }
}

/** Send a request with the user's token, and return only a successful response. */
export async function send(
  path: string,
  { method = 'GET', body, signal }: Options = {},
): Promise<Response> {
  // An empty base URL means same origin, which the Vite server proxies to the backend.
  const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
  const token = getSession()?.token
  let response: Response
  try {
    response = await fetch(`${baseUrl}/api${path}`, {
      method,
      signal,
      headers: {
        ...(token && { Authorization: `Bearer ${token}` }),
        ...(body && { 'Content-Type': 'application/json' }),
      },
      body: body && JSON.stringify(body),
    })
  } catch (error) {
    // A caller that stops its own request does not want to hear about a lost connection.
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new UnavailableError()
  }
  const serverNow = Date.parse(response.headers.get('Date') ?? '')
  if (serverNow) clockDifference = Date.now() - serverNow
  if (response.ok) return response
  // Read the reason first: ending the session closes the page, which stops its requests.
  const error = await readError(response)
  if (response.status === 401 && token) endSession(token)
  throw error
}

/**
 * Like send, but gives up when the server does not start to respond. After that, the response
 * may take as long as it needs.
 */
export async function openStream(path: string, options: Options): Promise<Response> {
  const opening = new AbortController()
  const timer = setTimeout(
    () => opening.abort(new DOMException('No response', 'TimeoutError')),
    TIMEOUT_MS,
  )
  const signals = [opening.signal, ...(options.signal ? [options.signal] : [])]
  try {
    return await send(path, { ...options, signal: AbortSignal.any(signals) })
  } finally {
    clearTimeout(timer)
  }
}

async function readError(response: Response): Promise<Error> {
  const body: unknown = await response.json().catch(() => null)
  if (typeof body !== 'object' || body === null || !('detail' in body)) {
    // Not from the API. The development proxy answers like this when the backend is down.
    return new UnavailableError()
  }
  const code = 'code' in body && typeof body.code === 'string' ? body.code : null
  const retryAfter = Number(response.headers.get('Retry-After')) || null
  if (typeof body.detail === 'string') {
    return new ApiError(response.status, body.detail, code, retryAfter)
  }
  const fields: Record<string, string> = {}
  for (const { loc, msg } of body.detail as { loc: (string | number)[]; msg: string }[]) {
    fields[loc[1] ?? ''] ??= msg.replace(/^Value error, /, '')
  }
  return new ApiError(response.status, 'Please check what you entered.', code, retryAfter, fields)
}

export function errorText(error: unknown): string {
  return error instanceof ApiError || error instanceof UnavailableError
    ? error.message
    : 'Something went wrong. Please try again.'
}
