import { useState } from 'react'
import type { Results } from '../api/results'
import { ALLERGENS, DIETS, count } from '../format'
import DishCard from './DishCard'
import type { CartControl } from './useCart'

const FIRST = 3
const MAX_NAMED = 6

interface Props {
  results: Results
  cart: CartControl
  canAdd: boolean
  isLocked: boolean
  onOpenCart: () => void
}

export default function Recommendations({ results, ...card }: Props) {
  const [isAll, setIsAll] = useState(false)
  const { dishes, total_dishes: total } = results
  const named = dishes.filter(({ is_named }) => is_named).length
  const first = named > 0 ? Math.min(named, MAX_NAMED) : FIRST
  const shown = isAll ? dishes : dishes.slice(0, first)
  const rest = dishes.length - first

  return (
    <section className="recommendations" aria-label="Dishes from the menu">
      <p className="recommendations-head">
        <strong>{count(total, 'dish', 'dishes')} from the menu</strong>
        <Filters restrictions={results.restrictions} />
      </p>
      <ul className="dishes">
        {shown.map((dish) => (
          <DishCard key={dish.id} dish={dish} {...card} />
        ))}
      </ul>
      {rest > 0 && (
        <button
          type="button"
          className="button-quiet"
          aria-expanded={isAll}
          onClick={() => setIsAll(!isAll)}
        >
          {isAll ? 'Show fewer dishes' : `Show ${count(rest, 'more dish', 'more dishes')}`}
        </button>
      )}
      {(isAll || rest <= 0) && total > dishes.length && (
        <p className="hint">
          {count(total - dishes.length, 'more dish', 'more dishes')} not shown. Ask Genie for
          something more specific.
        </p>
      )}
    </section>
  )
}

export function NothingFound({ restrictions }: Pick<Results, 'restrictions'>) {
  return (
    <section className="nothing-found" aria-label="No matching dishes">
      <h3>No matching dishes</h3>
      <p>
        No open restaurant near you has this. Try other words, a higher price or a longer delivery
        time.
      </p>
      <Filters restrictions={restrictions} />
    </section>
  )
}

/** The user's diet and allergies, as the search applied them. */
function Filters({ restrictions }: Pick<Results, 'restrictions'>) {
  if (!restrictions) return null
  const filters = [
    ...restrictions.diets.filter((diet) => diet !== 'nonveg').map((diet) => DIETS[diet]),
    ...restrictions.allergens.map((name) => `no ${ALLERGENS[name].toLowerCase()}`),
  ]
  return filters.length > 0 && <span className="filters">Filtered for: {filters.join(', ')}</span>
}
