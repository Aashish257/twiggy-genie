import { useRef, useState } from 'react'
import Field from '../components/Field'
import Icon from '../components/Icon'
import { CITIES } from '../format'
import { findMistakes } from './draft'
import type { Draft, Mistakes } from './draft'

type Location = Pick<Draft, 'city' | 'latitude' | 'longitude'>

interface Message {
  tone: 'busy' | 'done' | 'problem'
  text: string
}

interface Props {
  draft: Draft
  mistakes: Mistakes
  onChange: (part: Partial<Draft>) => void
}

export default function DeliveryLocation({ draft, mistakes, onChange }: Props) {
  const { city, latitude, longitude } = draft
  const [message, setMessage] = useState<Message | null>(null)
  /** The location that was removed because the city changed. */
  const [removed, setRemoved] = useState<Location | null>(null)
  const manual = useRef<HTMLDetailsElement>(null)
  /** Counts up, so that a late position cannot replace what was entered after asking for it. */
  const attempt = useRef(0)
  const isLocating = message?.tone === 'busy'
  const hasLocation = latitude !== '' && longitude !== ''

  function changeCity(next: string) {
    if (city && (latitude || longitude)) {
      // They belong to the old city. Restaurants in the new one would be too far away.
      setRemoved({ city, latitude, longitude })
      setMessage(null)
      onChange({ city: next, latitude: '', longitude: '' })
    } else if (removed && next === removed.city && !latitude && !longitude) {
      setRemoved(null)
      onChange(removed)
    } else {
      onChange({ city: next })
    }
  }

  function enter(part: Partial<Draft>) {
    attempt.current += 1
    setMessage(null)
    onChange(part)
  }

  function fail(text: string) {
    setMessage({ tone: 'problem', text })
    manual.current!.open = true
  }

  function locate() {
    if (isLocating) return
    if (!navigator.geolocation) {
      fail('This browser cannot share your location. Enter the coordinates below instead.')
      return
    }
    const current = ++attempt.current
    setMessage({ tone: 'busy', text: 'Finding your location…' })
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (current !== attempt.current) return
        const position = {
          latitude: coords.latitude.toFixed(5),
          longitude: coords.longitude.toFixed(5),
        }
        const { latitude, longitude } = findMistakes({ ...draft, ...position })
        if (latitude || longitude) {
          fail(
            'You seem to be outside India, where Twiggy Genie does not deliver.' +
              ' Enter the coordinates of your delivery address below.',
          )
          return
        }
        setRemoved(null)
        setMessage({
          tone: 'done',
          text:
            'Current location added. Check that it is where the food should go,' +
            ' and that the address and city match it.',
        })
        onChange(position)
      },
      (error) => {
        if (current !== attempt.current) return
        fail(
          error.code === error.PERMISSION_DENIED
            ? 'Location access is blocked. Allow it in your browser settings and try again,' +
                ' or enter the coordinates below.'
            : 'Your location is not available right now. Try again,' +
                ' or enter the coordinates below.',
        )
      },
      { timeout: 10_000 },
    )
  }

  return (
    <fieldset className="card">
      <legend>Delivery location</legend>
      <Field
        label="Address"
        name="delivery_address"
        autoComplete="street-address"
        maxLength={300}
        value={draft.delivery_address}
        error={mistakes.delivery_address}
        onChange={(event) => onChange({ delivery_address: event.target.value })}
      />
      <div className="field">
        <label htmlFor="city">City</label>
        <select
          id="city"
          name="city"
          value={city}
          aria-invalid={mistakes.city ? true : undefined}
          aria-describedby={mistakes.city && 'city-error'}
          onChange={(event) => changeCity(event.target.value)}
        >
          <option value="">Choose a city</option>
          {CITIES.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        {mistakes.city && (
          <p id="city-error" className="field-error">
            {mistakes.city}
          </p>
        )}
      </div>
      <div className="exact">
        <h3>Exact location</h3>
        <p className="hint">
          It decides which restaurants can deliver, and how long they need. The address alone is not
          enough, because Genie does not look it up.
        </p>
        <button
          type="button"
          name="locate"
          className="button button-secondary"
          aria-disabled={isLocating}
          onClick={locate}
        >
          {isLocating ? <span className="spinner" /> : <Icon name="locate" />}
          Use current location
        </button>
        <div role="status" className="location-status">
          {removed && !hasLocation && (
            <p className="location-problem">
              <Icon name="alert" />
              <span>
                The exact location in {removed.city} was removed, because you changed the city. Set
                it again for the new address.
              </span>
            </p>
          )}
          {message && (
            <p className={`location-${message.tone}`}>
              {message.tone !== 'busy' && (
                <Icon name={message.tone === 'done' ? 'check' : 'alert'} />
              )}
              <span>{message.text}</span>
            </p>
          )}
          {hasLocation && message?.tone !== 'busy' && (
            <p>
              <Icon name="pin" />
              <span>
                Location: {latitude}, {longitude}
              </span>
            </p>
          )}
        </div>
        <details ref={manual}>
          <summary>Enter coordinates yourself</summary>
          <div className="coordinates">
            <Field
              label="Latitude"
              name="latitude"
              inputMode="decimal"
              autoComplete="off"
              hint="6 to 38"
              value={latitude}
              error={mistakes.latitude}
              onChange={(event) => enter({ latitude: event.target.value })}
            />
            <Field
              label="Longitude"
              name="longitude"
              inputMode="decimal"
              autoComplete="off"
              hint="68 to 98"
              value={longitude}
              error={mistakes.longitude}
              onChange={(event) => enter({ longitude: event.target.value })}
            />
          </div>
        </details>
      </div>
    </fieldset>
  )
}
