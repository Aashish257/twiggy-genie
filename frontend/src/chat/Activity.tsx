import { useEffect, useState } from 'react'
import Icon from '../components/Icon'
import { count } from '../format'
import type { Running, Step } from './state'
import { describeStep } from './steps'

const ICONS = { done: 'check', failed: 'cross', waiting: 'alert', unknown: 'minus' } as const
// Read aloud, because the icons are hidden from screen readers.
const STATES = {
  running: 'Running',
  done: 'Completed',
  failed: 'Not completed',
  waiting: 'Waiting for you',
  unknown: 'Unknown',
}
const PHASES = {
  contacting: 'Contacting Genie…',
  working: 'Working…',
  thinking: 'Thinking…',
}
const SLOW_MS = 10_000

interface Props {
  steps: Step[]
  /** Null when Genie is not working on this message. */
  running: Running | null
  /** Fold the steps away, because the answer is there. */
  isAnswered: boolean
}

/** What Genie really did, step by step, as the server reported it. */
export default function Activity({ steps, running, isAnswered }: Props) {
  if (steps.length === 0 && !running) return null
  const isLive = running !== null && !running.isReconnecting
  const all = steps.map((step) => describeStep(step, isLive))
  const isToolRunning = all.at(-1)?.state === 'running'

  const list = (
    <ol className="steps" aria-label="Steps">
      {all.map(({ state, title, detail }, index) => (
        <li key={index} className={`step step-${state}`}>
          <span className="step-mark">
            {state === 'running' ? <span className="spinner" /> : <Icon name={ICONS[state]} />}
          </span>
          <div className="step-text">
            <p className="step-title">
              <span className="visually-hidden">{STATES[state]}: </span>
              {title}
            </p>
            {detail && <p className="step-detail">{detail}</p>}
            {/* A new key restarts the clock. */}
            {state === 'running' && <SlowNote key={index} />}
          </div>
        </li>
      ))}
      {running && !isToolRunning && (
        <li className="step step-status">
          <span className="step-mark">
            {running.isReconnecting ? (
              <Icon name="alert" />
            ) : (
              <span className="dots">
                <span />
                <span />
                <span />
              </span>
            )}
          </span>
          <div className="step-text">
            <p className="step-title">
              {running.isReconnecting ? 'Connection lost. Reconnecting…' : PHASES[running.phase]}
            </p>
            {isLive && <SlowNote key={`${steps.length}-${running.phase}`} />}
          </div>
        </li>
      )}
    </ol>
  )
  if (running || !isAnswered) return list

  const failed = all.filter(({ state }) => state === 'failed' || state === 'unknown').length
  return (
    <details className="activity">
      <summary>
        <span className="activity-title">Activity</span>
        <span>
          {count(steps.length, 'step')}
          {failed > 0 && `, ${failed} not completed`}
        </span>
      </summary>
      {list}
    </details>
  )
}

/** Appears when nothing new has arrived for a while. */
function SlowNote() {
  const [isSlow, setIsSlow] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), SLOW_MS)
    return () => clearTimeout(timer)
  }, [])

  return isSlow && <p className="step-detail">This is taking longer than usual.</p>
}
