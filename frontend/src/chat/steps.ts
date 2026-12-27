import type { Step } from './state'

const TOOLS: Record<string, { running: string; done: string }> = {
  search_restaurants: { running: 'Finding restaurants', done: 'Searched restaurants' },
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
  confirmation_not_found: 'the preview is no longer valid',
  confirmation_stale: 'something changed since the preview',
  different_restaurant: 'your cart has dishes from another restaurant',
  dish_not_allowed: 'it conflicts with your diet or allergies',
  dish_not_seen: 'the menu must be read first',
  limit_not_met: 'it is not within the delivery time or spice level that you set',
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

export type StepState = 'running' | 'done' | 'failed' | 'waiting' | 'unknown'

export interface StepDescription {
  state: StepState
  title: string
  /** What the tool found, or why it did not work. */
  detail: string | null
}

/** Without a live connection, nobody knows whether an unfinished step is still running. */
export function describeStep(
  { tool, isDone, code, detail }: Step,
  isLive: boolean,
): StepDescription {
  const names = TOOLS[tool] ?? { running: 'Working', done: 'Done' }
  if (!isDone) {
    return isLive
      ? { state: 'running', title: `${names.running}…`, detail: null }
      : { state: 'unknown', title: names.running, detail: 'No result received' }
  }
  if (code === 'approval_required') {
    return { state: 'waiting', title: 'Your approval is needed', detail: null }
  }
  if (code) {
    const reason = REASONS[code] ?? 'this was not possible'
    const sentence = reason[0].toUpperCase() + reason.slice(1)
    return { state: 'failed', title: names.running, detail: sentence }
  }
  return { state: 'done', title: names.done, detail }
}
