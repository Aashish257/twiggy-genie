import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText, request } from '../api/client'
import type { Cart } from '../api/types'
import { withNames } from './cart'

export interface CartControl {
  cart: Cart | null
  /** The cart could not be loaded. A cart from before may still be shown. */
  isUnavailable: boolean
  /** The user's change is on its way. */
  isBusy: boolean
  /** A newer cart is on its way. */
  isLoading: boolean
  /** Why the last change was refused. */
  error: string | null
  refresh: () => void
  /** Add one more of a dish. The caller shows why it was refused. */
  add: (dishId: string, onError: (text: string) => void) => void
  setQuantity: (dishId: string, quantity: number) => void
  remove: (dishId: string) => void
  clear: () => void
}

/** The cart as the backend sees it. The browser never calculates a price or a total. */
export function useCart(onEdit: () => void): CartControl {
  const [cart, setCart] = useState<Cart | null>(null)
  const [isUnavailable, setIsUnavailable] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  const [loading, setLoading] = useState(0)
  const [error, setError] = useState<string | null>(null)
  // One request after another, so that an old answer cannot replace a newer one.
  const queue = useRef<Promise<void>>(Promise.resolve())
  // Set at once, unlike the state, so that two quick clicks cannot make two changes.
  const isChanging = useRef(false)

  const load = useCallback(async () => {
    try {
      const cart = await request<Cart>('/cart')
      setCart(cart)
      setIsUnavailable(false)
      return cart
    } catch {
      setIsUnavailable(true)
      return null
    }
  }, [])

  const refresh = useCallback(() => {
    setLoading((loading) => loading + 1)
    setError(null) // It was about a cart that may be different now.
    queue.current = queue.current.then(async () => {
      await load()
      setLoading((loading) => loading - 1)
    })
  }, [load])

  useEffect(() => {
    queue.current = queue.current.then(async () => void (await load()))
  }, [load])

  function change(
    path: string,
    method: 'POST' | 'PATCH' | 'DELETE',
    body?: object,
    onError: (text: string) => void = setError,
  ) {
    if (isChanging.current) return
    isChanging.current = true
    setIsBusy(true)
    setError(null)
    queue.current = queue.current.then(async () => {
      try {
        setCart(await request<Cart>(`/cart${path}`, { method, body }))
        setIsUnavailable(false)
        onEdit()
      } catch (error) {
        onError(withNames(errorText(error), cart))
        // It is not known whether a lost request changed the cart.
        const now = await load()
        if (now?.version !== cart?.version) onEdit()
      } finally {
        isChanging.current = false
        setIsBusy(false)
      }
    })
  }

  return {
    cart,
    isUnavailable,
    isBusy,
    isLoading: loading > 0,
    error,
    refresh,
    add: (dishId, onError) =>
      change('/items', 'POST', { dish_id: dishId, quantity: 1 }, onError),
    setQuantity: (dishId, quantity) => change(`/items/${dishId}`, 'PATCH', { quantity }),
    remove: (dishId) => change(`/items/${dishId}`, 'DELETE'),
    clear: () => change('', 'DELETE'),
  }
}
