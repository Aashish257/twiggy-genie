import { useEffect, useState } from 'react'
import type { ComponentProps } from 'react'
import { Link } from 'react-router'
import { request } from '../api/client'
import type { Profile } from '../api/types'
import Icon from '../components/Icon'
import { DIETS, rupees } from '../format'
import GenieMark from './GenieMark'
import './welcome.css'

interface Suggestion {
  icon: ComponentProps<typeof Icon>['name']
  title: string
  /**
   * Sent as it is shown. It must not name an amount such as "under ₹300", because the backend
   * keeps that as a limit for the whole conversation. The profile applies to every search.
   */
  message: string
}

const SUGGESTIONS: Suggestion[] = [
  { icon: 'chilli', title: 'Spicy meals', message: 'Find me something spicy' },
  { icon: 'bolt', title: 'Quick delivery', message: 'What can arrive in 30 minutes?' },
  { icon: 'leaf', title: 'Vegetarian', message: 'Show me vegetarian dishes' },
  { icon: 'rupee', title: 'Easy on the wallet', message: 'Find me a budget-friendly meal' },
]

const MISSING: Record<string, string> = {
  diet: 'diet',
  allergens: 'allergies',
  delivery_address: 'address',
  city: 'city',
  latitude: 'exact location',
  longitude: 'exact location',
}

const list = new Intl.ListFormat('en-GB')

interface Props {
  isDisabled: boolean
  onSend: (message: string) => void
}

export default function Welcome({ isDisabled, onSend }: Props) {
  return (
    <div className="welcome">
      <header className="welcome-head">
        <GenieMark />
        <div>
          <p className="welcome-name">Genie, your food assistant</p>
          <h2>What's cooking today?</h2>
        </div>
      </header>
      <p className="welcome-intro">
        Tell me what you feel like eating, in your own words. I'll look for dishes that fit your
        diet, allergies and budget, and order nothing until you approve it.
      </p>
      <SavedProfile />
      <ul className="suggestions" aria-label="Suggestions">
        {SUGGESTIONS.map(({ icon, title, message }) => (
          <li key={title}>
            <button
              type="button"
              className="suggestion"
              disabled={isDisabled}
              onClick={() => onSend(message)}
            >
              <span className={`suggestion-icon suggestion-${icon}`}>
                <Icon name={icon} />
              </span>
              <span className="suggestion-text">
                <strong>{title}</strong> <span>{message}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** What Genie already knows, and what it still needs before it can order. */
function SavedProfile() {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [isFailed, setIsFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    request<Profile>('/profile', { signal: controller.signal }).then(setProfile, () => {
      if (!controller.signal.aborted) setIsFailed(true)
    })
    return () => controller.abort()
  }, [])

  // The chat works without this, and the profile page explains what is wrong.
  if (isFailed) return null
  // Keeps the room, so that the cards do not move under a finger.
  if (!profile) return <div className="saved" />

  const { city, diet, budget, missing_fields } = profile
  const missing = [...new Set(missing_fields.map((name) => MISSING[name] ?? name))]
  return (
    <div className="saved">
      {(city || diet || budget) && (
        <dl className="saved-facts">
          {city && <Fact name="City" value={city} />}
          {diet && <Fact name="Diet" value={DIETS[diet]} />}
          {budget && <Fact name="Budget" value={`${rupees(budget)} per order`} />}
        </dl>
      )}
      {missing.length > 0 && (
        <div className="saved-missing">
          <p>I still need your {list.format(missing)}.</p>
          <Link to="/profile">Complete your profile</Link>
        </div>
      )}
    </div>
  )
}

function Fact({ name, value }: { name: string; value: string }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{value}</dd>
    </div>
  )
}
