import type { Cart, Question } from '../api/types'

/** The same as in the backend, which checks it too. */
export const MAX_QUANTITY = 20

export const countItems = (cart: Cart | null) =>
  cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0

/** The backend writes the IDs of dishes and restaurants, but the user knows only their names. */
export function withNames(message: string, cart: Cart | null): string {
  const names = new Map(cart?.items.map((item) => [item.dish_id, item.name]))
  if (cart?.restaurant) names.set(cart.restaurant.id, cart.restaurant.name)
  return message.replace(/\b[DR]\d{3,4}\b/g, (id) => names.get(id) ?? id)
}

/** What is left of the budget, below zero if the cart is above it. Null without a budget. */
export function budgetLeft({ budget, total }: Cart): number | null {
  if (budget === null) return null
  // In paise, because 0.1 + 0.2 is not 0.3.
  return (toPaise(budget) - toPaise(total)) / 100
}

const toPaise = (amount: string) => Math.round(Number(amount) * 100)

/** Whether an order preview shows something else than what is in the cart now. */
export function isStale(question: Question | null, cart: Cart | null): boolean {
  if (!cart || question?.action !== 'order') return false
  // The order may exist already. Then the cart is empty, and only checking tells the user.
  if (question.may_have_happened) return false
  const list = (items: Cart['items']) =>
    items
      .map((item) => `${item.dish_id} ${item.quantity} ${item.unit_price}`)
      .sort()
      .join()
  return list(question.items) !== list(cart.items)
}

/** Which changes the backend would refuse, so that they are not even offered. */
export function limits({ problems }: Cart, dishId: string, quantity: number) {
  // It checks the dish again for every new quantity, also for a smaller one.
  const isFixed = problems.some(
    ({ code, dish_id }) =>
      code === 'restaurant_closed' || code === 'profile_incomplete' || dish_id === dishId,
  )
  const isOverBudget = problems.some(({ code }) => code === 'over_budget')
  return {
    canDecrease: !isFixed && quantity > 1,
    canIncrease: !isFixed && !isOverBudget && quantity < MAX_QUANTITY,
  }
}
