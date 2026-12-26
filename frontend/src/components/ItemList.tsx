import type { Item } from '../api/types'
import { rupees } from '../format'

/** Dishes and the total, exactly as the backend calculated them. */
export default function ItemList({ items, total }: { items: Item[]; total: string }) {
  return (
    <>
      <ul className="item-list">
        {items.map((item) => (
          <li key={item.dish_id}>
            <span className="item-quantity">{item.quantity} ×</span>
            <span className="item-name">{item.name}</span>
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
