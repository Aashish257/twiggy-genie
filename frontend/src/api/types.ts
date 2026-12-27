/** What the backend sends. Amounts are strings such as "456.00", so nothing is rounded. */

import type { Results } from './results'

export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg'
export type Allergen =
  | 'dairy'
  | 'egg'
  | 'gluten'
  | 'peanut'
  | 'shellfish'
  | 'soy'
  | 'tree_nut'

export interface TokenResponse {
  access_token: string
  expires_in: number
}

export interface Profile {
  diet: Diet | null
  /** An empty list means "no allergies", and null means "not stated". */
  allergens: Allergen[] | null
  delivery_address: string | null
  city: string | null
  latitude: number | null
  longitude: number | null
  budget: string | null
  missing_fields: string[]
}

export interface Item {
  dish_id: string
  name: string
  unit_price: string
  quantity: number
  line_total: string
}

export interface Problem {
  code: string
  message: string
  dish_id: string | null
}

export interface Cart {
  version: number
  restaurant: { id: string; name: string; is_open: boolean } | null
  items: Item[]
  total: string
  budget: string | null
  problems: Problem[]
}

export type OrderStatus =
  | 'placed'
  | 'accepted'
  | 'preparing'
  | 'out_for_delivery'
  | 'delivered'
  | 'cancelled'

export interface Order {
  id: string
  restaurant: { id: string; name: string }
  items: Item[]
  total: string
  delivery: { address: string; city: string }
  eta_minutes: number
  status: OrderStatus
  can_cancel: boolean
  placed_at: string
  accepted_at: string | null
  preparing_at: string | null
  out_for_delivery_at: string | null
  delivered_at: string | null
  cancelled_at: string | null
}

export interface OrderPage {
  total: number
  limit: number
  offset: number
  orders: Order[]
}

/** What a "yes" would approve. */
export interface Question {
  action: 'order' | 'cancellation'
  restaurant: string
  items: Item[]
  total: string
  address: string
  eta_minutes: number
  step: number
  total_steps: number
  /** Only for orders. After it, the server refuses the approval. */
  expires_at?: string | null
  may_have_happened: boolean
}

export type TurnStatus =
  | 'answered'
  | 'step_limit'
  | 'timed_out'
  | 'model_unavailable'
  | 'tools_unavailable'
  | 'unverified'

export interface ChatReply {
  conversation_id: string
  status: TurnStatus
  reply: string
  question: Question | null
  retry_after: number | null
  results?: Results | null
}

export interface Conversation {
  conversation_id: string
  messages: { role: 'user' | 'assistant'; text: string; results?: Results | null }[]
  question: Question | null
  running_message_id: string | null
}

export type TurnEvent =
  | { event: 'started'; data: { conversation_id: string; message_id: string } }
  | { event: 'thinking'; data: object }
  | { event: 'tool_started'; data: { step: number; tool: string } }
  | {
      event: 'tool_finished'
      data: { step: number; tool: string; code: string | null; detail: string | null }
    }
  | { event: 'reply'; data: ChatReply }
  | { event: 'failed'; data: { code: string | null; detail: string } }
