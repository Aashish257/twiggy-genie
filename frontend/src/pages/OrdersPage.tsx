import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router'
import { errorText, request } from '../api/client'
import type { Order, OrderPage } from '../api/types'
import Dialog from '../components/Dialog'
import ItemList from '../components/ItemList'
import Notice from '../components/Notice'
import { isActive } from '../format'
import OrderCard from '../orders/OrderCard'

const PAGE_SIZE = 10
const REFRESH_MS = 5000

export default function OrdersPage() {
  const [page, setPage] = useState<OrderPage | null>(null)
  const [offset, setOffset] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [cancelling, setCancelling] = useState<Order | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const query = `?limit=${PAGE_SIZE}&offset=${offset}`
        const next = await request<OrderPage>(`/orders${query}`, { signal })
        if (signal?.aborted) return
        setPage(next)
        setError(null)
      } catch (error) {
        if (!signal?.aborted) setError(errorText(error))
      }
    },
    [offset],
  )

  // Orders move on by themselves, so look again while one is on its way.
  const isWaiting = page?.orders.some((order) => isActive(order.status)) ?? true
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      if (!document.hidden) await load(controller.signal)
      if (isWaiting && !controller.signal.aborted) timer = setTimeout(refresh, REFRESH_MS)
    }
    void refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [load, isWaiting])

  const isCurrent = page?.offset === offset
  return (
    <div className="page">
      <title>Orders · Twiggy Genie</title>
      <h1>Your orders</h1>
      {notice && <Notice>{notice}</Notice>}
      {error && (
        <Notice
          tone="error"
          actions={
            <button type="button" className="button button-secondary" onClick={() => void load()}>
              Try again
            </button>
          }
        >
          {page ? `These orders may be out of date. ${error}` : error}
        </Notice>
      )}
      {!page && !error && (
        <p className="loading" role="status">
          Loading your orders…
        </p>
      )}
      {page?.total === 0 && (
        <div className="empty">
          <p>You have not ordered anything yet.</p>
          <Link className="button" to="/">
            Ask Genie for food
          </Link>
        </div>
      )}
      <div className="order-list" aria-busy={!isCurrent}>
        {page?.orders.map((order) => (
          <OrderCard
            key={order.id}
            order={order}
            onCancel={() => {
              setNotice(null)
              setCancelling(order)
            }}
          />
        ))}
      </div>
      {page && page.total > PAGE_SIZE && (
        <nav className="pager" aria-label="More orders">
          <button
            type="button"
            className="button button-secondary"
            disabled={offset === 0 || !isCurrent}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            Newer
          </button>
          <button
            type="button"
            className="button button-secondary"
            disabled={offset + PAGE_SIZE >= page.total || !isCurrent}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            Older
          </button>
        </nav>
      )}
      {cancelling && (
        <CancelDialog
          order={cancelling}
          onClose={(result) => {
            setCancelling(null)
            if (result) {
              setNotice(result)
              void load()
            }
          }}
        />
      )}
    </div>
  )
}

function CancelDialog({ order, onClose }: { order: Order; onClose: (result?: string) => void }) {
  const [isBusy, setIsBusy] = useState(false)

  async function cancel() {
    setIsBusy(true)
    try {
      await request<Order>(`/orders/${order.id}/cancel`, { method: 'POST' })
      onClose(`Your order from ${order.restaurant.name} is cancelled.`)
    } catch (error) {
      // For example too late. The list below then shows the real status.
      onClose(errorText(error))
    }
  }

  return (
    <Dialog title="Cancel this order?" onClose={() => !isBusy && onClose()}>
      <h2>Cancel this order?</h2>
      <p>{order.restaurant.name}</p>
      <ItemList items={order.items} total={order.total} />
      <p>This cannot be undone.</p>
      <div className="question-buttons">
        <button
          type="button"
          className="button button-secondary"
          disabled={isBusy}
          onClick={() => onClose()}
        >
          Keep order
        </button>
        <button type="button" className="button button-danger" disabled={isBusy} onClick={cancel}>
          {isBusy ? 'Cancelling…' : 'Yes, cancel order'}
        </button>
      </div>
    </Dialog>
  )
}
