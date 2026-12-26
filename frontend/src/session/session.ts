import { useSyncExternalStore } from 'react'
import type { TokenResponse } from '../api/types'
import { forgetChat, read, write } from './storage'

export interface Session {
  token: string
  email: string
  expiresAt: number
}

interface State {
  session: Session | null
  /** The session ran out, instead of the user logging out. */
  hasEnded: boolean
}

let state: State = { session: null, hasEnded: false }
let timer: ReturnType<typeof setTimeout> | undefined
const listeners = new Set<() => void>()

export function getSession(): Session | null {
  return state.session
}

export function useSession(): State {
  return useSyncExternalStore(subscribe, () => state)
}

export function signIn({ access_token, expires_in }: TokenResponse, email: string): void {
  email = email.trim().toLowerCase()
  // Somebody else's conversation and draft must not be shown.
  if (read('email') !== email) forgetChat()
  write('email', email)
  const session = { token: access_token, email, expiresAt: Date.now() + expires_in * 1000 }
  write('session', JSON.stringify(session))
  change({ session, hasEnded: false })
}

export function signOut(): void {
  forgetChat()
  write('email', null)
  write('session', null)
  change({ session: null, hasEnded: false })
}

/**
 * The backend no longer accepts the token. The conversation and the draft are kept, for when
 * the same user logs in again.
 */
export function endSession(token: string): void {
  // The answer to an old request must not end a new session.
  if (state.session?.token !== token) return
  write('session', null)
  change({ session: null, hasEnded: true })
}

/** Continue the session of this tab after a reload. */
export function restoreSession(): void {
  let session: Session | null = null
  try {
    session = JSON.parse(read('session') ?? 'null') as Session | null
  } catch {
    write('session', null)
  }
  change({ session, hasEnded: false })
}

function change(next: State): void {
  state = next
  clearTimeout(timer)
  if (state.session) {
    const { token, expiresAt } = state.session
    timer = setTimeout(() => endSession(token), Math.max(0, expiresAt - Date.now()))
  }
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
