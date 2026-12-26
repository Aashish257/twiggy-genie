import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { getSession, restoreSession, signIn, signOut } from './session'
import { read, write } from './storage'

const TOKEN = { access_token: 'token-1', expires_in: 60 }

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  signOut()
  vi.useRealTimers()
})

test('a session survives a reload, until it runs out', () => {
  signIn(TOKEN, 'a@example.com')
  vi.advanceTimersByTime(59_000)
  restoreSession()
  expect(getSession()?.token).toBe('token-1')

  vi.advanceTimersByTime(1000)

  expect(getSession()).toBeNull()
  expect(read('session')).toBeNull()
})

test('the same user finds the chat again after the session has ended', () => {
  signIn(TOKEN, 'a@example.com')
  write('draft', 'Something sp')
  vi.advanceTimersByTime(60_000)

  signIn(TOKEN, ' A@Example.com')

  expect(read('draft')).toBe('Something sp')
})

test('another user does not see the chat', () => {
  signIn(TOKEN, 'a@example.com')
  write('draft', 'Something sp')
  write('conversation', 'c-1')
  vi.advanceTimersByTime(60_000)

  signIn(TOKEN, 'b@example.com')

  expect(read('draft')).toBeNull()
  expect(read('conversation')).toBeNull()
})

test('logging out leaves nothing behind', () => {
  signIn(TOKEN, 'a@example.com')
  write('turn', 't-1')

  signOut()

  expect(sessionStorage).toHaveLength(0)
})

test('a damaged session is ignored', () => {
  write('session', '{"token')

  restoreSession()

  expect(getSession()).toBeNull()
})
