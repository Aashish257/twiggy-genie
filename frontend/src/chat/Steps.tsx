import Icon from '../components/Icon'
import { count } from '../format'
import type { Step } from './state'
import { describeStep } from './steps'

const ICONS = { running: 'wait', done: 'check', refused: 'cross', waiting: 'alert' } as const
const FEW = 4

/** What Genie really did, step by step. */
export default function Steps({ steps, isRunning }: { steps: Step[]; isRunning: boolean }) {
  if (steps.length === 0) return null
  const list = (
    <ol className="steps" aria-label="Steps">
      {steps.map((step, index) => {
        const { state, text } = describeStep(step)
        return (
          <li key={index} className={`step-${state}`}>
            <Icon name={ICONS[state]} />
            {text}
          </li>
        )
      })}
    </ol>
  )
  if (isRunning || steps.length <= FEW) return list
  return (
    <details className="more-steps">
      <summary>{count(steps.length, 'step')}</summary>
      {list}
    </details>
  )
}
