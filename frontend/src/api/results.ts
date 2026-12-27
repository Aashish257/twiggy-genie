import type { Allergen, Diet, Item } from './types'

/** What the tools returned for one answer. Nothing in it is taken from the model's text. */
export interface Results {
  /** The dishes that the answer names come first. */
  dishes: FoundDish[]
  /** Can be more than there are in the list. */
  total_dishes: number
  found_nothing: boolean
  restrictions: { diets: Diet[]; allergens: Allergen[] } | null
  cart: CartAfter | null
  /** Only after the server has saved the order. */
  order: PlacedOrder | null
  refusals: Refusal[]
}

export interface FoundDish {
  id: string
  name: string
  restaurant: string
  price: string
  veg_type: 'veg' | 'egg' | 'nonveg' | null
  jain_friendly: boolean
  allergens: Allergen[]
  /** From 0 to 5, like the rating. */
  spice_level: number | null
  rating: string | null
  eta_minutes: number | null
  is_named: boolean
}

/** The cart as it was right after the answer. */
export interface CartAfter {
  version: number
  restaurant: string | null
  items: Item[]
  total: string
  has_problems: boolean
  /** A limit from the conversation that this cart breaks. */
  broken_limit: string | null
  changes: CartChange[]
}

export interface PlacedOrder {
  id: string
  restaurant: string
  items: Item[]
  total: string
  eta_minutes: number
}

export interface CartChange {
  action: 'add' | 'set' | 'remove' | 'clear'
  name: string | null
  quantity: number | null
}

export interface Refusal {
  tool: string | null
  code: string
  detail: string | null
}
