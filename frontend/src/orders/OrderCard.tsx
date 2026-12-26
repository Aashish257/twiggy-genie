import type { Order } from '../api/types'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { ORDER_STATUS, formatDateTime, formatTime, isActive } from '../format'

const STEPS = ['placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered'] as const

export default function OrderCard({ order, onCancel }: { order: Order; onCancel: () => void }) {
  const isCancelled = order.status === 'cancelled'
  return (
    <article className="card order" aria-label={`Order from ${order.restaurant.name}`}>
      <header>
        <div>
          <h2>{order.restaurant.name}</h2>
          <p className="hint">Ordered {formatDateTime(order.placed_at)}</p>
        </div>
        <span className={`badge badge-${order.status}`}>{ORDER_STATUS[order.status]}</span>
      </header>
      {isCancelled ? (
        <p>Cancelled {formatDateTime(order.cancelled_at!)}. Nothing will be delivered.</p>
      ) : (
        <ol className="progress" aria-label="Progress">
          {STEPS.map((step) => {
            const reachedAt = order[`${step}_at`]
            return (
              <li
                key={step}
                className={reachedAt ? 'reached' : ''}
                aria-current={order.status === step ? 'step' : undefined}
              >
                <span className="progress-mark">{reachedAt && <Icon name="check" />}</span>
                <span>{ORDER_STATUS[step]}</span>
                <span className="hint">{reachedAt ? formatTime(reachedAt) : 'Not yet'}</span>
              </li>
            )
          })}
        </ol>
      )}
      <ItemList items={order.items} total={order.total} />
      <p className="hint">
        To {order.delivery.address}
        {isActive(order.status) && `. Estimated ${order.eta_minutes} minutes when ordered`}
      </p>
      {order.can_cancel && (
        <button type="button" className="button button-secondary" onClick={onCancel}>
          Cancel order
        </button>
      )}
    </article>
  )
}
