import type { Step } from './state'

const TOOLS: Record<string, { running: string; done: string }> = {
  search_restaurants: { running: 'Finding restaurants', done: 'Found restaurants' },
  get_menu: { running: 'Reading the menu', done: 'Read the menu' },
  add_to_cart: { running: 'Updating your cart', done: 'Updated your cart' },
  view_cart: { running: 'Checking your cart', done: 'Checked your cart' },
  preview_order: { running: 'Checking your order', done: 'Checked your order' },
  place_order: { running: 'Sending your approval', done: 'Sent your approval' },
  track_order: { running: 'Looking up your order', done: 'Looked up your order' },
  cancel_order: { running: 'Checking the cancellation', done: 'Cancelled your order' },
}

const REASONS: Record<string, string> = {
  allergy_not_verifiable: 'your allergy cannot be checked',
  cart_empty: 'your cart is empty',
  confirmation_expired: 'the preview is too old',
  confirmation_stale: 'something changed since the preview',
  different_restaurant: 'your cart has dishes from another restaurant',
  dish_not_allowed: 'it conflicts with your diet or allergies',
  dish_not_seen: 'the menu must be read first',
  not_deliverable: 'the restaurant does not deliver to you',
  order_not_cancellable: 'it is too late to cancel',
  order_not_found: 'there is no such order',
  over_budget: 'it is above your budget',
  profile_incomplete: 'your profile is incomplete',
  quantity_limit: 'at most 20 of each dish',
  repeated_call: 'this was already done',
  restaurant_closed: 'the restaurant is closed',
  tool_failed: 'there was no clear answer',
}

export type StepState = 'running' | 'done' | 'refused' | 'waiting'

export function describeStep({ tool, isDone, code, detail }: Step): {
  state: StepState
  text: string
} {
  const names = TOOLS[tool] ?? { running: 'Working', done: 'Done' }
  if (!isDone) return { state: 'running', text: `${names.running}…` }
  if (code === 'approval_required') return { state: 'waiting', text: 'Your approval is needed' }
  if (code) {
    const reason = REASONS[code] ?? 'this was not possible'
    return { state: 'refused', text: `${names.running}: ${reason}` }
  }
  return { state: 'done', text: detail ? `${names.done}: ${detail}` : names.done }
}
