import type { Order } from '../api/types'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { ORDER_STATUS, count, formatDateTime, isActive } from '../format'
import OrderTimeline from './OrderTimeline'

export default function OrderCard({ order, onCancel }: { order: Order; onCancel: () => void }) {
  const isCancelled = order.status === 'cancelled'
  return (
    <article
      className={`card order order-${order.status}`}
      aria-label={`Order from ${order.restaurant.name}`}
    >
      <header>
        <div>
          <h3>{order.restaurant.name}</h3>
          <p className="hint">Ordered {formatDateTime(order.placed_at)}</p>
        </div>
        <span className={`badge badge-${order.status}`}>
          {isCancelled && <Icon name="cross" />}
          {order.status === 'delivered' && <Icon name="check" />}
          {ORDER_STATUS[order.status]}
        </span>
      </header>
      {isCancelled && (
        <p className="order-stopped">
          Cancelled {formatDateTime(order.cancelled_at!)}. Nothing will be delivered.
        </p>
      )}
      <OrderTimeline order={order} />
      <div className="order-details">
        <div className="order-items">
          <ItemList items={order.items} total={order.total} />
        </div>
        <dl className="order-facts">
          <div>
            <dt>Delivery address</dt>
            <dd>{order.delivery.address}</dd>
          </div>
          {isActive(order.status) && (
            <div>
              <dt>Estimate when ordered</dt>
              <dd>{count(order.eta_minutes, 'minute')}</dd>
            </div>
          )}
          <div>
            <dt>Order ID</dt>
            <dd className="order-id">{order.id}</dd>
          </div>
        </dl>
        {order.can_cancel && (
          <button type="button" className="button button-secondary" onClick={onCancel}>
            Cancel order
          </button>
        )}
      </div>
    </article>
  )
}
