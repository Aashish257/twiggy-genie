import { UnavailableError } from './client'
import type { TurnEvent } from './types'

// The backend sends at least a comment every 15 seconds, so longer silence means that the
// connection is dead.
const SILENCE_MS = 40_000

/**
 * Read server-sent events while they arrive. The browser's own EventSource cannot be used,
 * because it sends neither a message nor a token.
 */
export async function* readEvents(
  response: Response,
  silenceMs = SILENCE_MS,
): AsyncGenerator<TurnEvent> {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await withTimeout(reader.read(), silenceMs)
      if (done) return
      buffer = (buffer + value).replaceAll('\r\n', '\n')
      const blocks = buffer.split('\n\n')
      buffer = blocks.pop()! // Not complete yet.
      for (const block of blocks) {
        const event = parse(block)
        if (event) yield event
      }
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new UnavailableError()
  } finally {
    reader.cancel().catch(() => {})
  }
}

function parse(block: string): TurnEvent | null {
  let event = ''
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
  }
  return event ? ({ event, data: JSON.parse(data.join('\n')) } as TurnEvent) : null
}

async function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new UnavailableError()), ms)
  })
  try {
    return await Promise.race([promise, timeout])
  } finally {
    clearTimeout(timer)
  }
}
