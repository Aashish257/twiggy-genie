import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, errorText, request } from '../api/client'
import type { Allergen, Diet, Profile } from '../api/types'
import Field from '../components/Field'
import Notice from '../components/Notice'
import { ALLERGENS, CITIES, DIETS } from '../format'

export default function ProfilePage() {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    request<Profile>('/profile', { signal: controller.signal }).then(setProfile, (error) => {
      if (!controller.signal.aborted) setError(errorText(error))
    })
    return () => controller.abort()
  }, [attempt])

  return (
    <div className="page">
      <title>Profile · Twiggy Genie</title>
      <h1>Your profile</h1>
      <p className="lead">Genie shows and orders only what fits your diet, allergies and budget.</p>
      {error && (
        <Notice
          tone="error"
          actions={
            <button
              type="button"
              className="button button-secondary"
              onClick={() => {
                setError(null)
                setAttempt(attempt + 1)
              }}
            >
              Try again
            </button>
          }
        >
          {error}
        </Notice>
      )}
      {!profile && !error && (
        <p className="loading" role="status">
          Loading your profile…
        </p>
      )}
      {profile && <ProfileForm profile={profile} onSaved={setProfile} />}
    </div>
  )
}

interface FormProps {
  profile: Profile
  onSaved: (profile: Profile) => void
}

function ProfileForm({ profile, onSaved }: FormProps) {
  const [diet, setDiet] = useState(profile.diet)
  const [allergens, setAllergens] = useState(profile.allergens)
  const [address, setAddress] = useState(profile.delivery_address ?? '')
  const [city, setCity] = useState(profile.city ?? '')
  const [latitude, setLatitude] = useState(profile.latitude?.toString() ?? '')
  const [longitude, setLongitude] = useState(profile.longitude?.toString() ?? '')
  const [budget, setBudget] = useState(profile.budget?.replace(/\.00$/, '') ?? '')
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle')
  const [error, setError] = useState<unknown>(null)
  const [locating, setLocating] = useState<string | null>(null)
  const fields = error instanceof ApiError ? error.fields : {}

  /** Any change means that the page shows something that is not saved. */
  function edit<T>(set: (value: T) => void) {
    return (value: T) => {
      setState('idle')
      set(value)
    }
  }

  function toggle(allergen: Allergen) {
    const chosen = allergens ?? []
    const without = chosen.filter((item) => item !== allergen)
    // Unticking the last one does not mean "no allergies". The user has to say that.
    const next = chosen.includes(allergen) ? without : [...chosen, allergen]
    edit(setAllergens)(next.length ? next : null)
  }

  function locate() {
    if (!navigator.geolocation) {
      setLocating('This browser cannot share your location. Enter it below.')
      return
    }
    setLocating('Finding your location…')
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        edit(setLatitude)(coords.latitude.toFixed(5))
        setLongitude(coords.longitude.toFixed(5))
        setLocating('Location filled in. Save to use it.')
      },
      () => setLocating('Your location is not available. Enter it below.'),
      { timeout: 10_000 },
    )
  }

  async function save() {
    setState('saving')
    setError(null)
    try {
      const body = {
        diet,
        allergens,
        delivery_address: address.trim() || null,
        city: city || null,
        latitude: latitude ? Number(latitude) : null,
        longitude: longitude ? Number(longitude) : null,
        budget: budget || null,
      }
      onSaved(await request<Profile>('/profile', { method: 'PATCH', body }))
      setState('saved')
    } catch (error) {
      setError(error)
      setState('idle')
    }
  }

  return (
    <form
      className="profile-form"
      onSubmit={(event) => {
        event.preventDefault()
        void save()
      }}
    >
      {profile.missing_fields.length > 0 && (
        <Notice>Fill in everything except the budget, so that Genie can find food for you.</Notice>
      )}
      <fieldset className="card">
        <legend>What do you eat?</legend>
        {Object.entries(DIETS).map(([value, label]) => (
          <label key={value} className="choice">
            <input
              type="radio"
              name="diet"
              checked={diet === value}
              onChange={() => edit(setDiet)(value as Diet)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      <fieldset className="card">
        <legend>Allergies</legend>
        <label className="choice">
          <input
            type="checkbox"
            checked={allergens?.length === 0}
            onChange={(event) => edit(setAllergens)(event.target.checked ? [] : null)}
          />
          I have no allergies
        </label>
        <div className="choices">
          {Object.entries(ALLERGENS).map(([value, label]) => (
            <label key={value} className="choice">
              <input
                type="checkbox"
                checked={allergens?.includes(value as Allergen) ?? false}
                onChange={() => toggle(value as Allergen)}
              />
              {label}
            </label>
          ))}
        </div>
        <p className="hint">
          The menus record only these seven. If you have another allergy, tell Genie in the chat. It
          then offers no food, because it cannot check for it.
        </p>
      </fieldset>
      <fieldset className="card">
        <legend>Delivery</legend>
        <Field
          label="Address"
          autoComplete="street-address"
          maxLength={300}
          value={address}
          error={fields.delivery_address}
          onChange={(event) => edit(setAddress)(event.target.value)}
        />
        <div className="field">
          <label htmlFor="city">City</label>
          <select id="city" value={city} onChange={(event) => edit(setCity)(event.target.value)}>
            <option value="">Choose a city</option>
            {CITIES.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </div>
        <p className="hint">
          Your exact location decides which restaurants can deliver and how long they need.
        </p>
        <button type="button" className="button button-secondary" onClick={locate}>
          Use my current location
        </button>
        {locating && <p role="status">{locating}</p>}
        <div className="pair">
          <Field
            label="Latitude"
            type="number"
            step="any"
            min={6}
            max={38}
            required={longitude !== ''}
            value={latitude}
            error={fields.latitude}
            onChange={(event) => edit(setLatitude)(event.target.value)}
          />
          <Field
            label="Longitude"
            type="number"
            step="any"
            min={68}
            max={98}
            required={latitude !== ''}
            value={longitude}
            error={fields.longitude}
            onChange={(event) => edit(setLongitude)(event.target.value)}
          />
        </div>
      </fieldset>
      <fieldset className="card">
        <legend>Budget</legend>
        <Field
          label="Most you want to spend on one order, in rupees"
          hint="Leave it empty for no limit."
          type="number"
          min={1}
          step="0.01"
          value={budget}
          error={fields.budget}
          onChange={(event) => edit(setBudget)(event.target.value)}
        />
      </fieldset>
      {error !== null && <Notice tone="error">{errorText(error)}</Notice>}
      <div className="form-end">
        <button type="submit" className="button" disabled={state === 'saving'}>
          {state === 'saving' ? 'Saving…' : 'Save profile'}
        </button>
        <p role="status">
          {state === 'saved' && (
            <>
              Saved.{' '}
              {profile.missing_fields.length === 0 && <Link to="/">Ask Genie for food</Link>}
            </>
          )}
        </p>
      </div>
    </form>
  )
}
