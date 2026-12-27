import { useCallback, useEffect, useState } from 'react'
import { errorText, request } from '../api/client'
import type { Order, OrderPage } from '../api/types'
import Icon from '../components/Icon'
import Notice from '../components/Notice'
import { isActive } from '../format'
import CancelDialog from '../orders/CancelDialog'
import type { Result } from '../orders/CancelDialog'
import EmptyOrders from '../orders/EmptyOrders'
import OrderCard from '../orders/OrderCard'
import '../orders/orders.css'

const PAGE_SIZE = 10
const REFRESH_MS = 5000

/**
 * Stays the same function, so that it runs once per result and not at every refresh. It takes the
 * focus, because the button that opened the dialog is gone after a cancellation.
 */
function showResult(element: HTMLElement | null) {
  element?.focus()
  element?.scrollIntoView?.({ block: 'nearest' })
}

export default function OrdersPage() {
  const [page, setPage] = useState<OrderPage | null>(null)
  const [offset, setOffset] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [cancelling, setCancelling] = useState<Order | null>(null)
  const [notice, setNotice] = useState<Result | null>(null)
  const [isRetrying, setIsRetrying] = useState(false)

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

  async function retry() {
    setIsRetrying(true)
    await load()
    setIsRetrying(false)
  }

  const isCurrent = page?.offset === offset
  const sections = page
    ? [
        { title: 'Active orders', orders: page.orders.filter((order) => isActive(order.status)) },
        { title: 'Order history', orders: page.orders.filter((order) => !isActive(order.status)) },
      ].filter(({ orders }) => orders.length > 0)
    : []
  const retryButton = (
    <button
      type="button"
      className="button button-secondary"
      disabled={isRetrying}
      onClick={() => void retry()}
    >
      {isRetrying ? 'Trying again…' : 'Try again'}
    </button>
  )
  return (
    <div className="orders">
      <title>Orders · Twiggy Genie</title>
      <div className="page">
        <h1>Your orders</h1>
        {notice && (
          <div ref={showResult} tabIndex={-1} className="orders-result">
            <Notice tone={notice.tone}>{notice.text}</Notice>
          </div>
        )}
        {page && error && (
          <Notice tone="error" actions={retryButton}>
            These orders may be out of date. {error}
          </Notice>
        )}
        {!page && error && (
          <section className="orders-message" role="alert">
            <Icon name="alert" />
            <h2>Your orders could not be loaded</h2>
            <p>{error}</p>
            {retryButton}
          </section>
        )}
        {!page && !error && <LoadingOrders />}
        {page?.total === 0 && <EmptyOrders />}
        {sections.map(({ title, orders }) => (
          <section key={title} className="order-section" aria-label={title} aria-busy={!isCurrent}>
            <h2>{title}</h2>
            <div className="order-list">
              {orders.map((order) => (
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
          </section>
        ))}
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
            <p>
              {page.offset + 1}–{page.offset + page.orders.length} of {page.total}
            </p>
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
      </div>
      {cancelling && (
        <CancelDialog
          // While the question is open, the order moves on.
          order={page?.orders.find(({ id }) => id === cancelling.id) ?? cancelling}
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

function LoadingOrders() {
  return (
    <div className="order-list" role="status">
      <span className="visually-hidden">Loading your orders…</span>
      {[1, 2].map((key) => (
        <div key={key} className="card order-skeleton" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  )
}
