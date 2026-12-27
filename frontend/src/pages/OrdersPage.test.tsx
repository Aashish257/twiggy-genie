import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Order, OrderPage } from '../api/types'
import OrdersPage from './OrdersPage'

const at = (minute: number) => `2026-12-26T10:${String(minute).padStart(2, '0')}:00Z`

const PLACED: Order = {
  id: '3f2a9c1b-0000-4000-8000-000000000001',
  restaurant: { id: 'R1', name: 'Spice Corner' },
  items: [
    { dish_id: 'D1', name: 'Noodles', unit_price: '250.00', quantity: 2, line_total: '500.00' },
  ],
  total: '500.00',
  delivery: { address: '12 Test Road', city: 'Pune' },
  eta_minutes: 25,
  status: 'placed',
  can_cancel: true,
  placed_at: at(1),
  accepted_at: null,
  preparing_at: null,
  out_for_delivery_at: null,
  delivered_at: null,
  cancelled_at: null,
}
const PREPARING: Order = {
  ...PLACED,
  status: 'preparing',
  accepted_at: at(2),
  preparing_at: at(3),
}
const DELIVERED: Order = {
  ...PREPARING,
  id: 'delivered',
  restaurant: { id: 'R2', name: 'Dosa House' },
  status: 'delivered',
  can_cancel: false,
  out_for_delivery_at: at(4),
  delivered_at: at(5),
}
const CANCELLED: Order = {
  ...PLACED,
  id: 'cancelled',
  restaurant: { id: 'R3', name: 'Pizza Place' },
  status: 'cancelled',
  can_cancel: false,
  accepted_at: at(2),
  cancelled_at: at(3),
}

const fetchMock = vi.fn<typeof fetch>()
const calls = () => fetchMock.mock.calls.map(([url, init]) => `${init?.method} ${url as string}`)
const answer = (body: object, status = 200) => Promise.resolve(Response.json(body, { status }))
const list = (orders: Order[], page: Partial<OrderPage> = {}) =>
  answer({ total: orders.length, limit: 10, offset: 0, orders, ...page })

function show() {
  render(
    <MemoryRouter initialEntries={['/orders']}>
      <Routes>
        <Route path="/" element={<p>Genie Chat</p>} />
        <Route path="/orders" element={<OrdersPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

const steps = (card: HTMLElement) =>
  within(card)
    .getAllByRole('listitem')
    .filter((item) => item.closest('ol'))

beforeEach(() => {
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  HTMLDialogElement.prototype.close = function () {
    this.open = false
  }
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  vi.stubEnv('VITE_API_BASE_URL', '')
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

test('without orders, the page leads to the chat', async () => {
  fetchMock.mockImplementation(() => list([]))
  show()
  expect(screen.getByRole('status').textContent).toBe('Loading your orders…')

  expect(await screen.findByRole('heading', { name: 'No orders yet' })).toBeTruthy()
  expect(screen.queryByRole('region')).toBeNull()
  fireEvent.click(screen.getByRole('link', { name: 'Ask Genie for food' }))

  expect(screen.getByText('Genie Chat')).toBeTruthy()
})

test('active orders are separate from the history', async () => {
  fetchMock.mockImplementation(() => list([CANCELLED, PREPARING, DELIVERED]))
  show()

  const active = within(await screen.findByRole('region', { name: 'Active orders' }))
  const history = within(screen.getByRole('region', { name: 'Order history' }))
  const names = (section: typeof active) =>
    section.getAllByRole('article').map((card) => within(card).getByRole('heading').textContent)
  expect(names(active)).toEqual(['Spice Corner'])
  expect(names(history)).toEqual(['Pizza Place', 'Dosa House'])

  const card = active.getByRole('article')
  for (const text of [PREPARING.id, 'Noodles', '2 ×', '12 Test Road', '25 minutes']) {
    expect(within(card).getByText(text)).toBeTruthy()
  }
  expect(within(card).getAllByText('₹500')).toHaveLength(2)
  expect(within(card).getByText(/^Ordered 26 Dec 2026/)).toBeTruthy()
  // An estimate says nothing about an order that has ended.
  expect(history.queryByText('25 minutes')).toBeNull()
  expect(history.queryByRole('button')).toBeNull()
})

test('the timeline shows only what has happened', async () => {
  fetchMock.mockImplementation(() => list([PREPARING, DELIVERED, CANCELLED]))
  show()

  const active = steps(await screen.findByRole('article', { name: 'Order from Spice Corner' }))
  expect(active.map((step) => step.children[1]!.textContent)).toEqual([
    'Placed',
    'Accepted',
    'Preparing',
    'Out for delivery',
    'Delivered',
  ])
  expect(active.map((step) => step.textContent.includes('Not yet'))).toEqual([
    false,
    false,
    false,
    true,
    true,
  ])
  expect(active.findIndex((step) => step.hasAttribute('aria-current'))).toBe(2)

  const delivered = steps(screen.getByRole('article', { name: 'Order from Dosa House' }))
  expect(delivered.some((step) => step.textContent.includes('Not yet'))).toBe(false)

  const card = screen.getByRole('article', { name: 'Order from Pizza Place' })
  expect(steps(card).map((step) => step.children[1]!.textContent)).toEqual([
    'Placed',
    'Accepted',
    'Cancelled',
  ])
  expect(within(card).getByText(/Nothing will be delivered/)).toBeTruthy()
})

test('after a failed start, trying again loads the orders', async () => {
  fetchMock.mockRejectedValueOnce(new TypeError('offline'))
  show()

  const alert = await screen.findByRole('alert')
  expect(alert.textContent).toContain('cannot be reached')
  expect(screen.queryByText('No orders yet')).toBeNull()
  let finish: (response: Response) => void
  fetchMock.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
  // With nothing left to follow, the page loads the list once more.
  fetchMock.mockImplementation(() => list([DELIVERED]))
  fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }))
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Trying again…' }).disabled).toBe(
    true,
  )
  finish!(await list([DELIVERED]))

  expect(await screen.findByRole('article')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('an active order is followed, and a failed refresh keeps it on the page', async () => {
  vi.useFakeTimers()
  fetchMock.mockImplementationOnce(() => list([PLACED]))
  fetchMock.mockImplementationOnce(() => list([PREPARING]))
  fetchMock.mockRejectedValueOnce(new TypeError('offline'))
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  show()
  await wait(0)
  const current = () => screen.getByRole('article').querySelector('[aria-current]')!.textContent
  expect(current()).toContain('Placed')

  await wait(5000)
  expect(current()).toContain('Preparing')
  await wait(5000)
  expect(screen.getByRole('alert').textContent).toContain('may be out of date')
  expect(current()).toContain('Preparing')
})

test('nothing is cancelled without the confirmation', async () => {
  fetchMock.mockImplementation(() => list([PREPARING]))
  show()
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel order' }))
  fireEvent.click(screen.getByRole('button', { name: 'Keep order' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(calls().some((call) => call.startsWith('POST'))).toBe(false)

  fetchMock.mockImplementation((_, init) =>
    init?.method === 'POST'
      ? answer({ code: 'order_not_cancellable', detail: 'It is too late' }, 409)
      : list([PREPARING]),
  )
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }))
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel order' }))
  expect((await screen.findByRole('alert')).textContent).toBe('It is too late')

  fetchMock.mockImplementation((_, init) =>
    init?.method === 'POST' ? answer(CANCELLED) : list([CANCELLED]),
  )
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }))
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel order' }))

  expect(await screen.findByText('Your order from Spice Corner is cancelled.')).toBeTruthy()
  expect(await screen.findByRole('region', { name: 'Order history' })).toBeTruthy()
  expect(calls().filter((call) => call.startsWith('POST'))).toEqual([
    `POST /api/orders/${PREPARING.id}/cancel`,
    `POST /api/orders/${PREPARING.id}/cancel`,
  ])
})

/** Opens the question, and answers the cancellation and what follows it. */
async function cancelWith(cancel: () => Promise<Response>, order: () => Promise<Response>) {
  fetchMock.mockImplementation(() => list([PREPARING]))
  show()
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel order' }))
  fetchMock.mockImplementation((url, init) => {
    if (init?.method === 'POST') return cancel()
    return (url as string).includes('?') ? list([PREPARING]) : order()
  })
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel order' }))
}
const offline = () => Promise.reject<Response>(new TypeError('offline'))

test('after a lost answer, the page says what really happened', async () => {
  await cancelWith(offline, () => answer({ ...CANCELLED, id: PREPARING.id }))

  expect(await screen.findByText('Your order from Spice Corner is cancelled.')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(calls().filter((call) => call.startsWith('POST'))).toHaveLength(1)
})

test('a cancellation that did not arrive is not shown as one', async () => {
  await cancelWith(offline, () => answer(PREPARING))

  const alert = await screen.findByRole('alert')
  expect(alert.textContent).toContain('not cancelled')
  expect(alert.textContent).toContain('Preparing')
})

test('without any connection, the result stays unknown', async () => {
  await cancelWith(offline, offline)

  expect((await screen.findByRole('alert')).textContent).toContain('not known')
})

test('an order that leaves while the question is open can only be kept', async () => {
  vi.useFakeTimers()
  fetchMock.mockImplementationOnce(() => list([PREPARING]))
  fetchMock.mockImplementation(() =>
    list([{ ...PREPARING, status: 'out_for_delivery', can_cancel: false }]),
  )
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  show()
  await wait(0)
  fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }))
  const dialog = within(screen.getByRole('dialog', { name: 'Cancel this order?' }))
  for (const text of ['Spice Corner', 'Noodles', 'Preparing']) {
    expect(dialog.getByText(text)).toBeTruthy()
  }
  expect(dialog.getAllByText('₹500').length).toBeGreaterThan(0)

  await wait(5000)

  expect(dialog.getByRole('status').textContent).toContain('can no longer be cancelled')
  expect(dialog.queryByRole('button', { name: 'Yes, cancel order' })).toBeNull()
  expect(dialog.getByRole('button', { name: 'Keep order' })).toBeTruthy()
})

test('older orders are on the next page', async () => {
  fetchMock.mockImplementationOnce(() => list([DELIVERED], { total: 11 }))
  show()
  const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name })
  await screen.findByRole('article')
  expect(button('Newer').disabled).toBe(true)

  fetchMock.mockImplementationOnce(() => list([CANCELLED], { total: 11, offset: 10 }))
  fireEvent.click(button('Older'))

  await waitFor(() => expect(screen.getByText('11–11 of 11')).toBeTruthy())
  expect(calls().at(-1)).toBe('GET /api/orders?limit=10&offset=10')
  expect(button('Older').disabled).toBe(true)
  expect(button('Newer').disabled).toBe(false)
})
