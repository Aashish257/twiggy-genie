import { useEffect, useState } from 'react'
import { checkHealth } from './api/health'

const STATUS_TEXT = {
  checking: 'Checking…',
  connected: 'Connected',
  unavailable: 'Unavailable',
}

export default function App() {
  const [status, setStatus] = useState<keyof typeof STATUS_TEXT>('checking')

  useEffect(() => {
    const controller = new AbortController()

    checkHealth(controller.signal).then(
      () => {
        if (!controller.signal.aborted) setStatus('connected')
      },
      () => {
        if (!controller.signal.aborted) setStatus('unavailable')
      },
    )

    return () => controller.abort()
  }, [])

  return (
    <main>
      <h1>Twiggy Genie</h1>
      <p role="status">Backend: {STATUS_TEXT[status]}</p>
    </main>
  )
}
