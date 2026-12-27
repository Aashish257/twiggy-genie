import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { Cart, Item } from '../api/types'
import Dialog from '../components/Dialog'
import Icon from '../components/Icon'
import Notice from '../components/Notice'
import { count, rupees } from '../format'
import { MAX_QUANTITY, budgetLeft, countItems, limits, withNames } from './cart'
import type { CartControl } from './useCart'
import './cart.css'

interface Props {
  control: CartControl
  /** Genie may be changing the cart right now, so the user has to wait. */
  isGenieWorking: boolean
  /** An order cannot be reviewed now, for example after too many messages. */
  isChatBlocked: boolean
  onReview: () => void
  /** Only when the cart covers the chat. */
  onClose?: () => void
}

export default function CartPanel(props: Props) {
  const { control, isGenieWorking, isChatBlocked, onReview, onClose } = props
  const { cart, isBusy, isUnavailable, error, refresh, setQuantity, remove, clear } = control
  const heading = useRef<HTMLHeadingElement>(null)
  /** The user has removed something, and the button for it disappears. */
  const isRemoving = useRef(false)
  const noteId = useId()
  const items = countItems(cart)
  const isLocked = isBusy || isGenieWorking

  useEffect(() => {
    if (isRemoving.current && document.activeElement === document.body) heading.current?.focus()
    isRemoving.current = false
  }, [cart])

  function removing(action: () => void) {
    isRemoving.current = true
    action()
  }

  let note = ''
  if (isGenieWorking) note = 'Genie is working. You can change the cart when it is done.'
  else if (cart?.problems.length) note = 'Solve the problems above to review your order.'

  const tryAgain = (
    <button type="button" className="button button-secondary" onClick={refresh}>
      Try again
    </button>
  )

  return (
    <div className="cart" aria-busy={isBusy}>
      <header className="cart-head">
        <h2 ref={heading} tabIndex={-1}>
          Your cart
        </h2>
        {items > 0 && <span className="cart-count">{count(items, 'item')}</span>}
        <p role="status" className="cart-status">
          {isBusy && 'Updating…'}
          {!isBusy && cart && items > 0 && (
            <span className="visually-hidden">
              {count(items, 'item')} in your cart, {rupees(cart.total)}
            </span>
          )}
        </p>
        {onClose && (
          <button type="button" className="cart-close" aria-label="Close cart" onClick={onClose}>
            <Icon name="cross" />
          </button>
        )}
      </header>

      {!cart && !isUnavailable && (
        <p className="cart-body loading" role="status">
          Loading your cart…
        </p>
      )}
      {!cart && isUnavailable && (
        <div className="cart-body">
          <Notice tone="error" actions={tryAgain}>
            Your cart could not be loaded.
          </Notice>
        </div>
      )}
      {cart && items === 0 && (
        <div className="cart-body cart-empty">
          <EmptyBowl />
          <h3>Your cart is empty</h3>
          <p>Tell Genie what you feel like eating. The dishes you choose appear here.</p>
          {error && <Notice tone="error">{error}</Notice>}
          {isUnavailable && (
            <Notice tone="error" actions={tryAgain}>
              This cart may be out of date.
            </Notice>
          )}
        </div>
      )}

      {cart && items > 0 && (
        <>
          <div className="cart-body">
            <div className="cart-restaurant">
              <span className="cart-shop">
                <Icon name="shop" />
              </span>
              <div>
                <h3>{cart.restaurant?.name}</h3>
                {cart.restaurant?.is_open === false && (
                  <span className="cart-closed">Closed now</span>
                )}
              </div>
              <ClearButton
                cart={cart}
                isLocked={isLocked}
                onClear={() => removing(clear)}
              />
            </div>
            {cart.problems
              .filter(({ dish_id }) => dish_id === null)
              .map((problem) => (
                <Notice key={problem.code}>
                  {withNames(problem.message, cart)}
                  {problem.code === 'profile_incomplete' && (
                    <>
                      {'. '}
                      <Link to="/profile">Complete your profile</Link>
                    </>
                  )}
                  {problem.code === 'restaurant_closed' &&
                    '. Clear the cart to order from another restaurant.'}
                  {problem.code === 'over_budget' && '. Take something out, or change your budget.'}
                </Notice>
              ))}
            <ul className="cart-items">
              {cart.items.map((item) => (
                <CartItem
                  key={item.dish_id}
                  item={item}
                  cart={cart}
                  isLocked={isLocked}
                  onQuantity={(quantity) => setQuantity(item.dish_id, quantity)}
                  onRemove={() => removing(() => remove(item.dish_id))}
                />
              ))}
            </ul>
          </div>
          <footer className="cart-foot">
            {error && <Notice tone="error">{error}</Notice>}
            {isUnavailable && (
              <Notice tone="error" actions={tryAgain}>
                This cart may be out of date.
              </Notice>
            )}
            <p className="total">
              <span>Total</span>
              <span className="amount">{rupees(cart.total)}</span>
            </p>
            <Budget cart={cart} />
            <button
              type="button"
              className="button button-wide"
              disabled={isLocked || isChatBlocked || isUnavailable || cart.problems.length > 0}
              aria-describedby={note ? noteId : undefined}
              onClick={onReview}
            >
              Review order
            </button>
            {note && (
              <p id={noteId} className="hint">
                {note}
              </p>
            )}
          </footer>
        </>
      )}
    </div>
  )
}

interface ItemProps {
  item: Item
  cart: Cart
  isLocked: boolean
  onQuantity: (quantity: number) => void
  onRemove: () => void
}

function CartItem({ item, cart, isLocked, onQuantity, onRemove }: ItemProps) {
  const { name, quantity } = item
  const { canDecrease, canIncrease } = limits(cart, item.dish_id, quantity)
  const problems = cart.problems.filter(({ dish_id }) => dish_id === item.dish_id)
  return (
    <li className={problems.length ? 'cart-invalid' : undefined}>
      <span className="item-name">{name}</span>
      <span className="amount">{rupees(item.line_total)}</span>
      <span className="item-price">{rupees(item.unit_price)} each</span>
      {problems.map((problem) => (
        <p key={problem.code} className="item-problem">
          <Icon name="alert" />
          <span>{withNames(problem.message, cart)}. Remove it to order.</span>
        </p>
      ))}
      <div className="quantity" role="group" aria-label={`Quantity of ${name}`}>
        <CartButton
          label={`One less ${name}`}
          icon="minus"
          isDisabled={isLocked || !canDecrease}
          onClick={() => onQuantity(quantity - 1)}
        />
        <output>{quantity}</output>
        <CartButton
          label={`One more ${name}`}
          icon="plus"
          isDisabled={isLocked || !canIncrease}
          onClick={() => onQuantity(quantity + 1)}
        />
      </div>
      <button
        type="button"
        className="button-quiet item-remove"
        aria-label={`Remove ${name}`}
        aria-disabled={isLocked}
        onClick={() => {
          if (!isLocked) onRemove()
        }}
      >
        Remove
      </button>
      {quantity >= MAX_QUANTITY && (
        <p className="item-price">You can order at most {MAX_QUANTITY} of the same dish.</p>
      )}
    </li>
  )
}

interface ButtonProps {
  label: string
  icon: 'minus' | 'plus'
  isDisabled: boolean
  onClick: () => void
}

/** Not really disabled, because the browser would then take the focus away at every change. */
function CartButton({ label, icon, isDisabled, onClick }: ButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-disabled={isDisabled}
      onClick={() => {
        if (!isDisabled) onClick()
      }}
    >
      <Icon name={icon} />
    </button>
  )
}

interface ClearProps {
  cart: Cart
  isLocked: boolean
  onClear: () => void
}

function ClearButton({ cart, isLocked, onClear }: ClearProps) {
  const [isAsking, setIsAsking] = useState(false)
  return (
    <>
      <button
        type="button"
        className="button-quiet"
        aria-disabled={isLocked}
        onClick={() => {
          if (!isLocked) setIsAsking(true)
        }}
      >
        Clear cart
      </button>
      {isAsking && (
        <Dialog title="Clear your cart?" onClose={() => setIsAsking(false)}>
          <h2>Clear your cart?</h2>
          <p>
            This removes {count(countItems(cart), 'item')} from {cart.restaurant?.name}.
          </p>
          <div className="question-buttons">
            <button
              type="button"
              className="button button-secondary"
              onClick={() => setIsAsking(false)}
            >
              Keep cart
            </button>
            <button
              type="button"
              className="button button-danger"
              disabled={isLocked}
              onClick={() => {
                setIsAsking(false)
                onClear()
              }}
            >
              Yes, clear cart
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}

function Budget({ cart }: { cart: Cart }) {
  const left = budgetLeft(cart)
  if (left === null || cart.budget === null) return null
  const used = Math.min(100, (Number(cart.total) / Number(cart.budget)) * 100)
  return (
    <div className={`cart-budget ${left < 0 ? 'cart-budget-over' : ''}`}>
      <div className="cart-budget-bar" aria-hidden="true">
        <span style={{ width: `${used}%` }} />
      </div>
      <p>
        <strong>
          {rupees(String(Math.abs(left)))} {left < 0 ? 'over' : 'left'}
        </strong>{' '}
        {left < 0 ? 'your' : 'of your'} {rupees(cart.budget)} budget
      </p>
    </div>
  )
}

/** Only decoration, so it is hidden from screen readers. */
function EmptyBowl() {
  return (
    <svg className="cart-bowl" viewBox="0 0 160 120" aria-hidden="true">
      <circle className="bowl-sun" cx="80" cy="58" r="50" />
      <path
        className="bowl-steam"
        d="M62 44c-7-8 7-12 0-22M80 40c-7-8 7-12 0-22M98 44c-7-8 7-12 0-22"
      />
      <path className="bowl-leaf" d="M34 62h92c0 26-18 42-46 42S34 88 34 62z" />
      <path className="bowl-rim" d="M28 60h104M64 106h32" />
    </svg>
  )
}
