import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import type { Profile } from '../api/types'
import Composer from './Composer'
import Welcome from './Welcome'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const PROFILE: Profile = {
  diet: 'jain',
  allergens: [],
  delivery_address: '12 Test Road',
  city: 'Pune',
  latitude: 18.5,
  longitude: 73.8,
  budget: '600.00',
  missing_fields: [],
}

function welcome(profile: Partial<Profile> | null, isDisabled = false) {
  const answer = profile
    ? Response.json({ ...PROFILE, ...profile })
    : Response.json({ detail: 'Broken' }, { status: 500 })
  const fetch = vi.fn(() => Promise.resolve(answer))
  vi.stubGlobal('fetch', fetch)
  const onSend = vi.fn()
  render(<Welcome isDisabled={isDisabled} onSend={onSend} />, { wrapper: MemoryRouter })
  return { onSend, fetch }
}

const facts = () => screen.queryAllByRole('definition').map((fact) => fact.textContent)

test('each suggestion sends the sentence on its card, without an amount', () => {
  const { onSend } = welcome({})

  const cards = screen.getAllByRole('button')
  expect(cards).toHaveLength(4)
  for (const card of cards) {
    fireEvent.click(card)
    const [message] = onSend.mock.lastCall as [string]
    expect(card.textContent).toContain(message)
    // The backend would keep it as a limit for the whole conversation.
    expect(message).not.toMatch(/₹|rupee|under|budget (of|is)/i)
  }
  expect(onSend).toHaveBeenCalledTimes(4)
})

test('suggestions wait while the chat cannot send', () => {
  const { onSend } = welcome({}, true)

  fireEvent.click(screen.getAllByRole('button')[0])
  expect(onSend).not.toHaveBeenCalled()
})

test('a complete profile shows its values', async () => {
  welcome({})

  await screen.findByText('Pune')
  expect(facts()).toEqual(['Pune', 'Jain', '₹600 per order'])
  expect(screen.queryByRole('link')).toBeNull()
})

test('a missing budget is not shown, and is not something to complete', async () => {
  welcome({ budget: null })

  await screen.findByText('Pune')
  expect(facts()).toEqual(['Pune', 'Jain'])
  expect(screen.queryByRole('link')).toBeNull()
})

test('an incomplete profile names what is missing and links to the profile', async () => {
  welcome({
    diet: null,
    budget: null,
    latitude: null,
    longitude: null,
    missing_fields: ['diet', 'latitude', 'longitude'],
  })

  const link = await screen.findByRole('link', { name: 'Complete your profile' })
  expect(link.getAttribute('href')).toBe('/profile')
  expect(screen.getByText('I still need your diet and exact location.')).toBeTruthy()
  expect(facts()).toEqual(['Pune'])
})

test('nothing is claimed about a profile that could not be loaded', async () => {
  const { fetch } = welcome(null)

  await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
  await new Promise((resolve) => setTimeout(resolve))
  expect(facts()).toEqual([])
  expect(screen.queryByRole('link')).toBeNull()
  expect(screen.getAllByRole('button')).toHaveLength(4)
})

test('Enter sends, but not with Shift, while composing, or without a text', () => {
  const onSend = vi.fn()
  const props = { onDraft: vi.fn(), isDisabled: false, onSend }
  const { rerender } = render(<Composer {...props} draft=" Dosa " />)
  const input = screen.getByRole('textbox', { name: 'Message to Genie' })

  // fireEvent returns false when the default, here a new line, is prevented.
  expect(fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })).toBe(true)
  fireEvent.keyDown(input, { key: 'Enter', isComposing: true })
  expect(onSend).not.toHaveBeenCalled()

  expect(fireEvent.keyDown(input, { key: 'Enter' })).toBe(false)
  expect(onSend).toHaveBeenCalledExactlyOnceWith('Dosa')

  rerender(<Composer {...props} draft="  " />)
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(onSend).toHaveBeenCalledOnce()
})
