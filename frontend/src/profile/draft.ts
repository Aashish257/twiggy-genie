import type { Allergen, Diet, Profile } from '../api/types'

/** What the form shows. Numbers are texts, because they can be half typed. */
export interface Draft {
  diet: Diet | null
  /** An empty list means "no allergies", and null means "not answered". */
  allergens: Allergen[] | null
  delivery_address: string
  city: string
  latitude: string
  longitude: string
  /** Null means "no limit". An empty text is an amount that is still to be typed. */
  budget: string | null
}

export type Mistakes = Partial<Record<keyof Draft, string>>

interface Requirement {
  label: string
  fields: (keyof Draft)[]
  /** The name of the control that answers it. */
  control: string
}

/** What the backend needs before Genie can order. The budget is optional. */
export const REQUIREMENTS: Requirement[] = [
  { label: 'Diet', fields: ['diet'], control: 'diet' },
  { label: 'Allergies', fields: ['allergens'], control: 'allergens' },
  { label: 'Address', fields: ['delivery_address'], control: 'delivery_address' },
  { label: 'City', fields: ['city'], control: 'city' },
  { label: 'Exact location', fields: ['latitude', 'longitude'], control: 'locate' },
]

// The same limits as in the backend.
export const LATITUDE = { min: 6, max: 38 }
export const LONGITUDE = { min: 68, max: 98 }

export function toDraft(profile: Profile): Draft {
  return {
    diet: profile.diet,
    allergens: profile.allergens,
    delivery_address: profile.delivery_address ?? '',
    city: profile.city ?? '',
    latitude: profile.latitude?.toString() ?? '',
    longitude: profile.longitude?.toString() ?? '',
    budget: profile.budget?.replace(/\.00$/, '') ?? null,
  }
}

/** A text that is not a number stays, so that it counts as a change. */
const toNumber = (text: string) => (text.trim() === '' ? null : Number(text) || text)

function toBody(draft: Draft) {
  return {
    diet: draft.diet,
    allergens: draft.allergens && [...draft.allergens].sort(),
    delivery_address: draft.delivery_address.trim().replace(/\s+/g, ' ') || null,
    city: draft.city || null,
    latitude: toNumber(draft.latitude),
    longitude: toNumber(draft.longitude),
    budget: draft.budget && String(Number(draft.budget) || draft.budget),
  }
}

/** The body of the request: only what differs from the saved profile. */
export function changes(draft: Draft, profile: Profile): Partial<ReturnType<typeof toBody>> {
  const body = toBody(draft)
  const saved = toBody(toDraft(profile))
  const changed = Object.entries(body).filter(
    ([key, value]) => JSON.stringify(value) !== JSON.stringify(saved[key as keyof Draft]),
  )
  const result: Partial<typeof body> = Object.fromEntries(changed)
  if ('latitude' in result || 'longitude' in result) {
    // The backend refuses half a location.
    result.latitude = body.latitude
    result.longitude = body.longitude
  }
  return result
}

export function isAnswered({ fields }: Requirement, draft: Draft): boolean {
  const body = toBody(draft)
  return fields.every((field) => body[field] !== null)
}

export function findMistakes(draft: Draft): Mistakes {
  const mistakes: Mistakes = {}
  const latitude = draft.latitude.trim()
  const longitude = draft.longitude.trim()
  if (latitude || longitude) {
    if (!isWithin(latitude, LATITUDE)) {
      mistakes.latitude = `Enter a number from ${LATITUDE.min} to ${LATITUDE.max}`
    }
    if (!isWithin(longitude, LONGITUDE)) {
      mistakes.longitude = `Enter a number from ${LONGITUDE.min} to ${LONGITUDE.max}`
    }
  }
  if (draft.budget !== null) {
    const budget = draft.budget.trim()
    if (!budget) mistakes.budget = 'Enter an amount, or choose “No limit”'
    else if (!/^\d{1,8}(\.\d{1,2})?$/.test(budget) || Number(budget) === 0) {
      mistakes.budget = 'Enter an amount above zero, like 350 or 350.50'
    }
  }
  return mistakes
}

const isWithin = (text: string, { min, max }: typeof LATITUDE) =>
  /^\d+(\.\d+)?$/.test(text) && Number(text) >= min && Number(text) <= max

/** Move to a control, also if it is in a section that is closed. */
export function focusControl(name: string): void {
  const control = document.getElementsByName(name)[0]
  const section = control?.closest('details')
  if (section) section.open = true
  control?.focus()
}
