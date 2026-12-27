import { Link } from 'react-router'
import type { PlacedOrder } from '../api/results'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { count } from '../format'
import './order-review.css'
import './order-placed.css'

/** Everything here is what the server saved, and it exists only after the server has saved it. */
export default function OrderPlaced({ order }: { order: PlacedOrder }) {
  return (
    <section className="order-review order-placed" aria-label="Order placed">
      <header>
        <span className="placed-mark">
          <Icon name="check" />
        </span>
        <div>
          <p className="placed-label">Order placed</p>
          <h3>Your order is placed.</h3>
        </div>
      </header>
      <p className="review-restaurant">
        <Icon name="shop" />
        {order.restaurant}
      </p>
      <div className="review-items">
        <ItemList items={order.items} total={order.total} hasUnitPrices />
      </div>
      <dl className="review-facts">
        <div>
          <Icon name="scooter" />
          <dt>Estimated delivery time</dt>
          <dd>{count(order.eta_minutes, 'minute')}</dd>
        </div>
        <div>
          <Icon name="orders" />
          <dt>Order ID</dt>
          <dd className="placed-id">{order.id}</dd>
        </div>
      </dl>
      <div className="review-buttons">
        <Link className="button" to="/orders">
          <Icon name="scooter" /> Track your order
        </Link>
      </div>
    </section>
  )
}
