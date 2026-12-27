import type { Allergen, Diet, OrderStatus } from './api/types'

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const dateTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
const time = new Intl.DateTimeFormat('en-IN', { timeStyle: 'short' })

export const rupees = (amount: string) => money.format(Number(amount)).replace(/\.00$/, '')
export const formatDateTime = (value: string) => dateTime.format(new Date(value))
export const formatTime = (value: string) => time.format(new Date(value))
export const count = (number: number, one: string, many = `${one}s`) =>
  `${number} ${number === 1 ? one : many}`

export function formatWait(seconds: number): string {
  if (seconds < 60) return count(seconds, 'second')
  return count(Math.ceil(seconds / 60), 'minute')
}

export const DIETS: Record<Diet, string> = {
  veg: 'Vegetarian',
  jain: 'Jain',
  eggetarian: 'Eggetarian',
  nonveg: 'Non-vegetarian',
}

export const ALLERGENS: Record<Allergen, string> = {
  dairy: 'Dairy',
  egg: 'Egg',
  gluten: 'Gluten',
  peanut: 'Peanut',
  shellfish: 'Shellfish',
  soy: 'Soy',
  tree_nut: 'Tree nuts',
}

export const CITIES = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune']

export const ORDER_STATUS: Record<OrderStatus, string> = {
  placed: 'Placed',
  accepted: 'Accepted',
  preparing: 'Preparing',
  out_for_delivery: 'Out for delivery',
  delivered: 'Delivered',
  cancelled: 'Cancelled',
}

/** Whether the order can still change by itself. */
export const isActive = (status: OrderStatus) => status !== 'delivered' && status !== 'cancelled'
