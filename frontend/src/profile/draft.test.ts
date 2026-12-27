import { expect, test } from 'vitest'
import type { Profile } from '../api/types'
import { changes, findMistakes, REQUIREMENTS, isAnswered, toDraft } from './draft'

const EMPTY: Profile = {
  diet: null,
  allergens: null,
  delivery_address: null,
  city: null,
  latitude: null,
  longitude: null,
  budget: null,
  missing_fields: ['diet', 'allergens', 'delivery_address', 'city', 'latitude', 'longitude'],
}
const SAVED: Profile = {
  diet: 'veg',
  allergens: ['dairy', 'soy'],
  delivery_address: '12 Test Road',
  city: 'Pune',
  latitude: 18.5204,
  longitude: 73.8567,
  budget: '300.00',
  missing_fields: [],
}

test.each([EMPTY, SAVED, { ...SAVED, budget: '350.50', allergens: [] }])(
  'an untouched form changes nothing and has no mistakes',
  (profile) => {
    expect(changes(toDraft(profile), profile)).toEqual({})
    expect(findMistakes(toDraft(profile))).toEqual({})
  },
)

test('only what is different is sent, so an untouched budget cannot change', () => {
  const draft = toDraft(SAVED)
  expect(changes({ ...draft, diet: 'jain' }, SAVED)).toEqual({ diet: 'jain' })
  expect(changes({ ...draft, budget: '500' }, SAVED)).toEqual({ budget: '500' })
  expect(changes({ ...draft, budget: null }, SAVED)).toEqual({ budget: null })
})

test('another way to write the same value is not a change', () => {
  const draft = {
    ...toDraft(SAVED),
    allergens: ['soy' as const, 'dairy' as const],
    delivery_address: ' 12  Test Road ',
    latitude: '18.52040',
    budget: '300.0',
  }
  expect(changes(draft, SAVED)).toEqual({})
})

test('no allergies and no answer are different', () => {
  expect(changes({ ...toDraft(EMPTY), allergens: [] }, EMPTY)).toEqual({ allergens: [] })
  expect(changes({ ...toDraft(SAVED), allergens: null }, SAVED)).toEqual({ allergens: null })
  const allergies = REQUIREMENTS.find(({ fields }) => fields.includes('allergens'))!
  expect(isAnswered(allergies, toDraft(EMPTY))).toBe(false)
  expect(isAnswered(allergies, { ...toDraft(EMPTY), allergens: [] })).toBe(true)
})

test('the coordinates are always sent together', () => {
  expect(changes({ ...toDraft(SAVED), latitude: '18.6' }, SAVED)).toEqual({
    latitude: 18.6,
    longitude: 73.8567,
  })
  expect(changes({ ...toDraft(SAVED), latitude: '', longitude: '' }, SAVED)).toEqual({
    latitude: null,
    longitude: null,
  })
})

test.each([
  ['18.5', '', 'longitude'],
  ['', '73.8', 'latitude'],
  ['north', '73.8', 'latitude'],
  ['73.8', '18.5', 'latitude'],
  ['18.5', '-73.8', 'longitude'],
])('the location %s, %s is a mistake', (latitude, longitude, field) => {
  const draft = { ...toDraft(SAVED), latitude, longitude }
  expect(findMistakes(draft)).toHaveProperty(field)
  expect(changes(draft, SAVED)).not.toEqual({})
})

test.each(['', ' ', '0', '-5', '1,000', '10.555', '1e3', '123456789', 'cheap'])(
  'the budget "%s" is a mistake, and never means "no limit"',
  (budget) => {
    const draft = { ...toDraft(SAVED), budget }
    expect(findMistakes(draft)).toHaveProperty('budget')
    expect(changes(draft, SAVED).budget).not.toBeNull()
  },
)

test('the budget is not required', () => {
  expect(REQUIREMENTS.flatMap(({ fields }) => fields)).not.toContain('budget')
})
