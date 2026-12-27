import { useState } from 'react'
import type { FoundDish } from '../api/results'
import Icon from '../components/Icon'
import { ALLERGENS, rupees } from '../format'
import type { CartControl } from './useCart'

const KINDS = { veg: 'Vegetarian', egg: 'Egg dish', nonveg: 'Non-vegetarian' }
const SPICE = ['Not spicy', 'Mild', 'Mild', 'Medium', 'Spicy', 'Very spicy']

interface Props {
  dish: FoundDish
  cart: CartControl
  /** Older dishes may break an allergy or limit that the user has mentioned since. */
  canAdd: boolean
  isLocked: boolean
  onOpenCart: () => void
}

export default function DishCard({ dish, cart, canAdd, isLocked, onOpenCart }: Props) {
  const [error, setError] = useState<string | null>(null)
  const { name, restaurant, veg_type, spice_level, rating, eta_minutes, allergens } = dish
  const inCart = cart.cart?.items.find(({ dish_id }) => dish_id === dish.id)?.quantity ?? 0
  const isDisabled = isLocked || cart.isBusy || !cart.cart

  function add() {
    if (isDisabled) return
    setError(null)
    // The backend writes IDs, but the user knows only names.
    cart.add(dish.id, (text) =>
      setError(text.replaceAll(dish.id, name).replace(/\bR\d{3,4}\b/g, restaurant)),
    )
  }

  return (
    <li className="dish">
      {/* There are no photos of these dishes, and one of another dish would mislead. */}
      <span className="dish-picture" aria-hidden="true">
        <Icon name="pot" />
      </span>
      <div className="dish-text">
        <h3>{name}</h3>
        <p className="dish-restaurant">{restaurant}</p>
        <ul className="dish-facts" aria-label={`About ${name}`}>
          {veg_type && (
            <li className={`dish-kind dish-${veg_type}`}>
              <span className="dish-mark" aria-hidden="true" />
              {KINDS[veg_type]}
            </li>
          )}
          {dish.jain_friendly && <li>Jain-friendly</li>}
          {rating !== null && (
            <li>
              <Icon name="star" />
              <span className="visually-hidden">Rated </span>
              {Number(rating).toFixed(1)}
              <span className="visually-hidden"> of 5</span>
            </li>
          )}
          {spice_level !== null && (
            <li>
              <Icon name="chilli" />
              {SPICE[spice_level]}
            </li>
          )}
          {eta_minutes !== null && (
            <li>
              <Icon name="scooter" />
              About {eta_minutes} min
            </li>
          )}
        </ul>
        {allergens.length > 0 && (
          <p className="dish-allergens">
            Contains {allergens.map((name) => ALLERGENS[name].toLowerCase()).join(', ')}
          </p>
        )}
      </div>
      <div className="dish-buy">
        <span className="dish-price">{rupees(dish.price)}</span>
        {inCart > 0 && (
          <span className="dish-added">
            <Icon name="check" /> {inCart} in cart
          </span>
        )}
        {canAdd && inCart === 0 && (
          <button
            type="button"
            className="button"
            aria-label={`Add to cart: ${name}`}
            // Not really disabled, because the browser would then take the focus away.
            aria-disabled={isDisabled}
            onClick={add}
          >
            Add to cart
          </button>
        )}
        {inCart > 0 && (
          <button
            type="button"
            className="button button-secondary open-cart"
            aria-label={`View cart: ${name}`}
            onClick={onOpenCart}
          >
            View cart
          </button>
        )}
      </div>
      {error && (
        <p className="dish-error" role="alert">
          {error}
        </p>
      )}
    </li>
  )
}
