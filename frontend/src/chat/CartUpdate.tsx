import type { CartAfter, CartChange } from '../api/results'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { rupees } from '../format'
import type { CartControl } from './useCart'

interface Props {
  after: CartAfter
  cart: CartControl
}

function describe({ action, name, quantity }: CartChange): string {
  const dish = name ?? 'a dish'
  switch (action) {
    case 'add':
      return `Added ${quantity} × ${dish}`
    case 'set':
      return `Changed ${dish} to ${quantity}`
    case 'remove':
      return `Removed ${dish}`
    case 'clear':
      return 'Emptied the cart'
  }
}

/** What Genie really did to the cart, whatever its text says. */
export default function CartUpdate({ after, cart }: Props) {
  const { changes, items, broken_limit } = after
  const now = cart.cart
  const isOld = now !== null && !cart.isLoading && !cart.isBusy && now.version !== after.version
  const title = changes.length > 0 ? 'Cart updated' : 'In your cart'

  return (
    <section className="cart-update" aria-label={title}>
      <header>
        <Icon name={changes.length > 0 ? 'check' : 'orders'} />
        <h3>{title}</h3>
        {after.restaurant && <span className="cart-update-shop">{after.restaurant}</span>}
      </header>
      {changes.length > 0 && (
        <ul className="cart-changes" aria-label="Changes">
          {changes.map((change, index) => (
            <li key={index}>{describe(change)}</li>
          ))}
        </ul>
      )}
      {items.length > 0 ? (
        <ItemList items={items} total={after.total} />
      ) : (
        <p className="cart-update-note">The cart is empty.</p>
      )}
      {broken_limit !== null && (
        <p className="cart-update-warning">
          <Icon name="alert" />
          <span>
            This is above the limit of {rupees(broken_limit)} that you gave Genie, so Genie cannot
            order it. Take something out, or tell Genie a new limit.
          </span>
        </p>
      )}
      {after.has_problems && (
        <p className="cart-update-warning">
          <Icon name="alert" />
          <span>This cart cannot be ordered yet. Your cart shows the reason.</span>
        </p>
      )}
      {isOld && <p className="cart-update-note">Your cart has changed since this answer.</p>}
    </section>
  )
}
