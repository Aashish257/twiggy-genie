/**
 * What survives a reload. sessionStorage belongs to one tab and is gone when it closes.
 */
const PREFIX = 'twiggy.'

export type ChatKey = 'conversation' | 'turn' | 'draft'
/** `profile` holds what was not saved in the profile form when the session ended. */
type Key = ChatKey | 'profile' | 'session' | 'email'

export function read(key: Key): string | null {
  return sessionStorage.getItem(PREFIX + key)
}

export function write(key: Key, value: string | null): void {
  if (value) sessionStorage.setItem(PREFIX + key, value)
  else sessionStorage.removeItem(PREFIX + key)
}

/** Forget the chat, and what was typed but not sent or saved. */
export function forgetChat(): void {
  for (const key of ['conversation', 'turn', 'draft', 'profile'] as const) write(key, null)
}
