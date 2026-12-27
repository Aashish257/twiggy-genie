import type { Item } from '../api/types'
import { rupees } from '../format'

interface Props {
  items: Item[]
  total: string
  /** Also show what one of each dish costs. */
  hasUnitPrices?: boolean
}

/** Dishes and the total, exactly as the backend calculated them. */
export default function ItemList({ items, total, hasUnitPrices = false }: Props) {
  return (
    <>
      <ul className="item-list">
        {items.map((item) => (
          <li key={item.dish_id}>
            <span className="item-quantity">{item.quantity} ×</span>
            <span className="item-name">
              {item.name}
              {hasUnitPrices && (
                <span className="item-unit">{rupees(item.unit_price)} each</span>
              )}
            </span>
            <span className="amount">{rupees(item.line_total)}</span>
          </li>
        ))}
      </ul>
      <p className="total">
        <span>Total</span>
        <span className="amount">{rupees(total)}</span>
      </p>
    </>
  )
}
