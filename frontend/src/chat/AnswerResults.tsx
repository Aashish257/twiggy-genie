import type { Results } from '../api/results'
import CartUpdate from './CartUpdate'
import Recommendations, { NothingFound } from './Recommendations'
import Refusals from './Refusals'
import type { CartControl } from './useCart'
import './answer.css'

interface Props {
  results: Results
  cart: CartControl
  /** Only the latest answer respects everything that the user has said. */
  isLatest: boolean
  isLocked: boolean
  onOpenCart: () => void
}

/** The facts next to an answer. They come from the server, and never from Genie's text. */
export default function AnswerResults({ results, cart, isLatest, isLocked, onOpenCart }: Props) {
  const hasChanged = (results.cart?.changes.length ?? 0) > 0
  const dishes = results.dishes.length > 0 && (
    <Recommendations
      results={results}
      cart={cart}
      canAdd={isLatest}
      isLocked={isLocked}
      onOpenCart={onOpenCart}
    />
  )
  return (
    <>
      <Refusals refusals={results.refusals} />
      {results.cart && <CartUpdate after={results.cart} cart={cart} />}
      {results.found_nothing && !results.cart && (
        <NothingFound restrictions={results.restrictions} />
      )}
      {/* After a change, the menu that Genie read for it is only extra information. */}
      {dishes && hasChanged ? (
        <details className="activity">
          <summary>
            <span className="activity-title">Menu</span>
            <span>Dishes that Genie looked at</span>
          </summary>
          {dishes}
        </details>
      ) : (
        dishes
      )}
    </>
  )
}
