import type { Order } from '../api/types'
import Icon from '../components/Icon'
import { ORDER_STATUS, formatTime } from '../format'

const STEPS = [
  { name: 'placed', icon: 'orders' },
  { name: 'accepted', icon: 'shop' },
  { name: 'preparing', icon: 'pot' },
  { name: 'out_for_delivery', icon: 'scooter' },
  { name: 'delivered', icon: 'home' },
] as const

/** The steps with the times the backend recorded. A cancelled order ends where it stopped. */
export default function OrderTimeline({ order }: { order: Order }) {
  const isCancelled = order.status === 'cancelled'
  const steps = isCancelled ? STEPS.filter(({ name }) => order[`${name}_at`]) : STEPS
  return (
    <ol className="timeline" aria-label="Progress">
      {steps.map(({ name, icon }) => {
        const reachedAt = order[`${name}_at`]
        const isCurrent = order.status === name
        const isDone = reachedAt && (!isCurrent || name === 'delivered')
        return (
          <li
            key={name}
            className={reachedAt ? 'reached' : undefined}
            aria-current={isCurrent ? 'step' : undefined}
          >
            <span className="timeline-mark">
              <Icon name={isDone ? 'check' : icon} />
            </span>
            <span className="timeline-name">{ORDER_STATUS[name]}</span>
            <span className="timeline-time">{reachedAt ? formatTime(reachedAt) : 'Not yet'}</span>
          </li>
        )
      })}
      {isCancelled && (
        <li className="stopped" aria-current="step">
          <span className="timeline-mark">
            <Icon name="cross" />
          </span>
          <span className="timeline-name">{ORDER_STATUS.cancelled}</span>
          <span className="timeline-time">{formatTime(order.cancelled_at!)}</span>
        </li>
      )}
    </ol>
  )
}
