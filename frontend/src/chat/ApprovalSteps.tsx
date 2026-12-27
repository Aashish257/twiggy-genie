import Icon from '../components/Icon'

const STEPS = ['Review', 'Final approval']

/** Where the user is in the two approvals of an expensive order, as the server counts them. */
export default function ApprovalSteps({ current }: { current: number }) {
  return (
    <ol className="approval-steps" aria-label="Approval steps">
      {STEPS.map((name, index) => {
        const isDone = index + 1 < current
        return (
          <li
            key={name}
            className={isDone ? 'approval-done' : undefined}
            aria-current={index + 1 === current ? 'step' : undefined}
          >
            <span className="approval-mark">{isDone ? <Icon name="check" /> : index + 1}</span>
            <span>
              {name}
              {isDone && <span className="visually-hidden">, completed</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
