import { useEffect, useState } from 'react'

/** The seconds until a moment, counting down to 0. */
export function useCountdown(until: number | null): number {
  const [now, setNow] = useState(() => Date.now())
  const isOver = until === null || until <= now

  useEffect(() => {
    if (until === null) return
    const update = () => setNow(Date.now())
    const first = setTimeout(update)
    const timer = isOver ? undefined : setInterval(update, 1000)
    return () => {
      clearTimeout(first)
      clearInterval(timer)
    }
  }, [until, isOver])

  return isOver ? 0 : Math.ceil((until - now) / 1000)
}
