import { useState } from 'react'
import { ApiError, errorText, request } from '../api/client'
import type { Order } from '../api/types'
import Dialog from '../components/Dialog'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { ORDER_STATUS, formatDateTime } from '../format'

export interface Result {
  tone: 'success' | 'error'
  text: string
}

interface Props {
  order: Order
  /** Without a result, nothing was asked of the server. */
  onClose: (result?: Result) => void
}

async function cancelOrder({ id, restaurant }: Order): Promise<Result> {
  const cancelled: Result = {
    tone: 'success',
    text: `Your order from ${restaurant.name} is cancelled.`,
  }
  try {
    await request<Order>(`/orders/${id}/cancel`, { method: 'POST' })
    return cancelled
  } catch (error) {
    // The server has refused it, for example because it is too late.
    if (error instanceof ApiError && error.status < 500) {
      return { tone: 'error', text: errorText(error) }
    }
  }
  // The answer is lost, but the server may have cancelled the order.
  try {
    const { status } = await request<Order>(`/orders/${id}`)
    if (status === 'cancelled') return cancelled
    const text = `Your order was not cancelled. Its status is “${ORDER_STATUS[status]}”. You can try again.`
    return { tone: 'error', text }
  } catch {
    return {
      tone: 'error',
      text:
        'The connection is lost, so it is not known whether your order was cancelled.' +
        ' Its status appears here when the connection is back.',
    }
  }
}

/** Asks before an order is cancelled, and then says what the server has really done. */
export default function CancelDialog({ order, onClose }: Props) {
  const [isBusy, setIsBusy] = useState(false)
  const isTooLate = !order.can_cancel && !isBusy

  async function cancel() {
    setIsBusy(true)
    onClose(await cancelOrder(order))
  }

  return (
    <Dialog title="Cancel this order?" className="cancel" onClose={() => !isBusy && onClose()}>
      <header>
        <span className="cancel-mark">
          <Icon name="alert" />
        </span>
        <div>
          <h2>Cancel this order?</h2>
          <p className="hint">Ordered {formatDateTime(order.placed_at)}</p>
        </div>
      </header>
      <div className="cancel-order">
        <p className="cancel-restaurant">
          <span>{order.restaurant.name}</span>
          <span className="badge">{ORDER_STATUS[order.status]}</span>
        </p>
        <ItemList items={order.items} total={order.total} />
      </div>
      <p className="cancel-warning" role="status">
        {isTooLate ? (
          <>
            <strong>It is too late.</strong> This order can no longer be cancelled.
          </>
        ) : (
          <>
            <strong>This cannot be undone.</strong> Nothing will be delivered.
          </>
        )}
      </p>
      <div className="cancel-buttons">
        <button
          type="button"
          className="button button-secondary"
          disabled={isBusy}
          onClick={() => onClose()}
        >
          Keep order
        </button>
        {!isTooLate && (
          <button
            type="button"
            className="button button-danger"
            disabled={isBusy}
            aria-busy={isBusy}
            onClick={() => void cancel()}
          >
            {isBusy && <span className="spinner" />}
            {isBusy ? 'Cancelling…' : 'Yes, cancel order'}
          </button>
        )}
      </div>
    </Dialog>
  )
}
