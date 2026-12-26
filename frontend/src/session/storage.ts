/**
 * What survives a reload. sessionStorage belongs to one tab and is gone when it closes.
 */
const PREFIX = 'twiggy.'

export type ChatKey = 'conversation' | 'turn' | 'draft'

export function read(key: ChatKey | 'session' | 'email'): string | null {
  return sessionStorage.getItem(PREFIX + key)
}

export function write(key: ChatKey | 'session' | 'email', value: string | null): void {
  if (value) sessionStorage.setItem(PREFIX + key, value)
  else sessionStorage.removeItem(PREFIX + key)
}

export function forgetChat(): void {
  for (const key of ['conversation', 'turn', 'draft'] as const) write(key, null)
}
