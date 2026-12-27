import type { Refusal } from '../api/results'
import Icon from '../components/Icon'

const REASONS: Record<string, { title: string; text: string }> = {
  over_budget: { title: 'Above your budget', text: 'The total would be above your budget.' },
  dish_not_allowed: {
    title: 'Not suitable for you',
    text: 'It conflicts with your diet or allergies.',
  },
  limit_not_met: {
    title: 'Not within your limits',
    text: 'It takes longer, or is more or less spicy, than you asked for.',
  },
  allergy_not_verifiable: {
    title: 'Your allergy cannot be checked',
    text: 'The menus do not record it, so Genie offers no dishes in this conversation.',
  },
  different_restaurant: {
    title: 'From another restaurant',
    text: 'A cart holds dishes from one restaurant. Clear your cart to change it.',
  },
  restaurant_closed: { title: 'Restaurant closed', text: 'It takes no orders now.' },
  quantity_limit: { title: 'Too many of one dish', text: 'You can order at most 20 of each.' },
  not_deliverable: { title: 'No delivery to you', text: 'This restaurant is too far away.' },
}
const RESULTS: Record<string, string> = {
  add_to_cart: 'Not added to your cart.',
  preview_order: 'Nothing was ordered.',
}

/** Why the server refused something, in fixed words. */
export default function Refusals({ refusals }: { refusals: Refusal[] }) {
  // Genie may try the same again with another quantity. The last reason is enough.
  const last = new Map(refusals.map((refusal) => [refusal.code, refusal]))
  return [...last.values()].map(({ code, tool, detail }) => {
    const reason = REASONS[code]
    if (!reason) return null
    return (
      <section key={code} className="refusal" aria-label={reason.title}>
        <Icon name="alert" />
        <div>
          <h3>{reason.title}</h3>
          <p>
            {tool && RESULTS[tool]} {detail ? `${detail.replace(/\.$/, '')}.` : reason.text}
          </p>
        </div>
      </section>
    )
  })
}
