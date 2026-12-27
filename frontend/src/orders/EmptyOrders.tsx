import { Link } from 'react-router'
import Icon from '../components/Icon'

export default function EmptyOrders() {
  return (
    <section className="orders-message">
      <DeliveryScooter />
      <h2>No orders yet</h2>
      <p>Tell Genie what you are craving. Once you order, you can follow it here.</p>
      <Link className="button" to="/">
        <Icon name="chat" /> Ask Genie for food
      </Link>
    </section>
  )
}

/** Drawn for this page. Only decoration, so it is hidden from screen readers. */
function DeliveryScooter() {
  return (
    <svg className="scooter" viewBox="0 0 360 240" aria-hidden="true">
      <path
        className="art-sand"
        d="M44 200C14 158 30 92 82 66s92 6 140-22 104 2 114 60-2 74-20 96z"
      />
      <circle className="art-sun" cx="276" cy="72" r="20" />
      {/* Trees and ground */}
      <path className="art-leaf-pale" d="M52 200v-34M322 200v-26" />
      <path
        className="art-leaf-soft"
        d="M52 120c16 14 20 34 0 54-20-20-16-40 0-54zM322 138c13 11 16 27 0 43-16-16-13-32 0-43z"
      />
      <path className="art-line" d="M22 201h316M120 214h90M232 214h24" />
      {/* Speed */}
      <path className="art-speed" d="M34 112h38M18 134h48M40 156h26" />
      {/* Rack and box */}
      <path className="art-frame" d="M92 134h56" />
      <rect className="art-dark" x="84" y="70" width="68" height="62" rx="8" />
      <path className="art-leaf" d="M92 70h52a8 8 0 0 1 8 8v8H84v-8a8 8 0 0 1 8-8z" />
      <path className="art-cream" d="M104 118c-1-15 10-22 29-21-1 15-11 24-25 21z" />
      <path className="art-vein" d="M101 123c5-9 12-14 21-18" />
      {/* Body */}
      <path
        className="art-leaf"
        d="M84 180c-2-24 14-40 40-40h44c9 0 13 6 14 14l2 14h26l14-62h16l10 48c2 10-2 14-8 16l-24 6c-6 6-12 8-20 8H96c-8 0-12-2-12-4z"
      />
      <path className="art-dark" d="M120 140c0-7 5-11 12-11h40c8 0 12 4 12 11z" />
      <path className="art-frame" d="M232 108l-6-22M210 84h22M246 158l12 26" />
      <circle className="art-sun" cx="240" cy="112" r="7" />
      {/* Wheels */}
      <circle className="art-tyre" cx="112" cy="184" r="17" />
      <circle className="art-tyre" cx="258" cy="184" r="17" />
      <circle className="art-sun" cx="112" cy="184" r="5" />
      <circle className="art-sun" cx="258" cy="184" r="5" />
      {/* What Genie heard: a warm bowl */}
      <path
        className="art-bubble"
        d="M176 8h58a12 12 0 0 1 12 12v34a12 12 0 0 1-12 12h-34l-14 12v-12h-10a12 12 0 0 1-12-12V20a12 12 0 0 1 12-12z"
      />
      <path className="art-bowl" d="M184 38h42c0 12-8 18-21 18s-21-6-21-18z" />
      <path className="art-steam" d="M196 32c-4-5 4-7 0-13M206 32c-4-5 4-7 0-13M216 32c-4-5 4-7 0-13" />
    </svg>
  )
}
