import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText, request } from '../api/client'
import type { Cart } from '../api/types'

export interface CartControl {
  cart: Cart | null
  /** The cart could not be loaded. A cart from before may still be shown. */
  isUnavailable: boolean
  isBusy: boolean
  /** Why the last change was refused. */
  error: string | null
  refresh: () => void
  setQuantity: (dishId: string, quantity: number) => void
  remove: (dishId: string) => void
  clear: () => void
}

/** The cart as the backend sees it. The browser never calculates a price or a total. */
export function useCart(onEdit: () => void): CartControl {
  const [cart, setCart] = useState<Cart | null>(null)
  const [isUnavailable, setIsUnavailable] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // One request after another, so that an old answer cannot replace a newer one.
  const queue = useRef<Promise<void>>(Promise.resolve())

  const refresh = useCallback(() => {
    queue.current = queue.current.then(async () => {
      try {
        setCart(await request<Cart>('/cart'))
        setIsUnavailable(false)
      } catch {
        setIsUnavailable(true)
      }
    })
  }, [])

  useEffect(refresh, [refresh])

  function change(path: string, method: 'PATCH' | 'DELETE', body?: object) {
    setIsBusy(true)
    setError(null)
    queue.current = queue.current.then(async () => {
      try {
        setCart(await request<Cart>(`/cart${path}`, { method, body }))
        setIsUnavailable(false)
        onEdit()
      } catch (error) {
        setError(errorText(error))
        refresh() // It is not known whether a lost request changed the cart.
      } finally {
        setIsBusy(false)
      }
    })
  }

  return {
    cart,
    isUnavailable,
    isBusy,
    error,
    refresh,
    setQuantity: (dishId, quantity) => change(`/items/${dishId}`, 'PATCH', { quantity }),
    remove: (dishId) => change(`/items/${dishId}`, 'DELETE'),
    clear: () => change('', 'DELETE'),
  }
}
