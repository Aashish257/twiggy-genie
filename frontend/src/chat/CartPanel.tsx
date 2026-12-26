import { Link } from 'react-router'
import Icon from '../components/Icon'
import Notice from '../components/Notice'
import { rupees } from '../format'
import type { CartControl } from './useCart'

const MAX_QUANTITY = 20

interface Props {
  control: CartControl
  /** Genie is working, so an order cannot be reviewed now. */
  isChatBusy: boolean
  onReview: () => void
}

export default function CartPanel({ control, isChatBusy, onReview }: Props) {
  const { cart, isBusy, isUnavailable, error, refresh, setQuantity, remove, clear } = control

  if (!cart) {
    return isUnavailable ? (
      <Notice
        tone="error"
        actions={
          <button type="button" className="button button-secondary" onClick={refresh}>
            Try again
          </button>
        }
      >
        Your cart could not be loaded.
      </Notice>
    ) : (
      <p className="loading" role="status">
        Loading your cart…
      </p>
    )
  }

  if (cart.items.length === 0) {
    return <p className="empty">Your cart is empty. Tell Genie what you feel like eating.</p>
  }

  return (
    <div className="cart" aria-busy={isBusy}>
      <div className="cart-head">
        <p className="cart-restaurant">{cart.restaurant?.name}</p>
        <button type="button" className="button-quiet" disabled={isBusy} onClick={clear}>
          Clear
        </button>
      </div>
      <ul className="cart-items">
        {cart.items.map((item) => (
          <li key={item.dish_id}>
            <span className="item-name">{item.name}</span>
            <span className="amount">{rupees(item.line_total)}</span>
            <span className="item-price">{rupees(item.unit_price)} each</span>
            <div className="quantity" role="group" aria-label={`Quantity of ${item.name}`}>
              <button
                type="button"
                aria-label={`One less ${item.name}`}
                disabled={isBusy || item.quantity <= 1}
                onClick={() => setQuantity(item.dish_id, item.quantity - 1)}
              >
                <Icon name="minus" />
              </button>
              <output>{item.quantity}</output>
              <button
                type="button"
                aria-label={`One more ${item.name}`}
                disabled={isBusy || item.quantity >= MAX_QUANTITY}
                onClick={() => setQuantity(item.dish_id, item.quantity + 1)}
              >
                <Icon name="plus" />
              </button>
            </div>
            <button
              type="button"
              className="button-quiet item-remove"
              aria-label={`Remove ${item.name}`}
              disabled={isBusy}
              onClick={() => remove(item.dish_id)}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
      <p className="total">
        <span>Total</span>
        <span className="amount">{rupees(cart.total)}</span>
      </p>
      {cart.budget && <p className="hint">Your budget is {rupees(cart.budget)}.</p>}
      {error && <Notice tone="error">{error}</Notice>}
      {isUnavailable && <Notice tone="error">This cart may be out of date.</Notice>}
      {cart.problems.map((problem) => (
        <Notice key={problem.code + problem.dish_id}>
          {problem.message}
          {problem.code === 'profile_incomplete' && (
            <>
              {' '}
              <Link to="/profile">Complete your profile</Link>
            </>
          )}
        </Notice>
      ))}
      <button
        type="button"
        className="button button-wide"
        disabled={isBusy || isChatBusy || isUnavailable || cart.problems.length > 0}
        onClick={onReview}
      >
        Review order
      </button>
    </div>
  )
}
