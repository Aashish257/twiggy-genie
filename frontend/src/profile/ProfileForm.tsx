import { useEffect, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link } from 'react-router'
import { ApiError, errorText, request } from '../api/client'
import type { Profile } from '../api/types'
import Icon from '../components/Icon'
import Notice from '../components/Notice'
import { getSession } from '../session/session'
import { read, write } from '../session/storage'
import AllergyChoice from './AllergyChoice'
import BudgetChoice from './BudgetChoice'
import Completion from './Completion'
import DeliveryLocation from './DeliveryLocation'
import DietChoice from './DietChoice'
import { changes, findMistakes, focusControl, toDraft } from './draft'
import type { Draft, Mistakes } from './draft'

interface Props {
  profile: Profile
  onSaved: (profile: Profile) => void
}

export default function ProfileForm({ profile, onSaved }: Props) {
  const [draft, setDraft] = useState<Draft>(() => ({ ...toDraft(profile), ...readUnsaved() }))
  const [mistakes, setMistakes] = useState<Mistakes>({})
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle')
  const [error, setError] = useState<unknown>(null)
  const isDirty = Object.keys(changes(draft, profile)).length > 0
  const isSaving = state === 'saving'
  const isComplete = profile.missing_fields.length === 0

  // Used now. It must not come back at a later visit.
  useEffect(() => write('profile', null), [])

  // When the session ends, the login page replaces this one. Keep the input for afterwards.
  useEffect(
    () => () => {
      if (getSession() || !read('email')) return
      const saved = toDraft(profile)
      const unsaved = Object.entries(draft).filter(
        ([key, value]) => value !== saved[key as keyof Draft],
      )
      if (unsaved.length) write('profile', JSON.stringify(Object.fromEntries(unsaved)))
    },
    [draft, profile],
  )

  function change(part: Partial<Draft>) {
    setDraft((draft) => ({ ...draft, ...part }))
    setMistakes((mistakes) => {
      const left = { ...mistakes }
      for (const field of Object.keys(part)) delete left[field as keyof Draft]
      return left
    })
    if (state === 'saved') setState('idle')
  }

  function showMistakes(found: Mistakes) {
    flushSync(() => setMistakes(found))
    const first = Object.keys(draft).find((field) => found[field as keyof Draft])
    if (first) focusControl(first)
  }

  async function save() {
    if (isSaving) return
    setError(null)
    const found = findMistakes(draft)
    if (Object.keys(found).length > 0) {
      showMistakes(found)
      return
    }
    setMistakes({})
    setState('saving')
    try {
      const body = changes(draft, profile)
      const saved = await request<Profile>('/profile', { method: 'PATCH', body })
      onSaved(saved)
      setDraft((now) => {
        // What was changed while saving is still unsaved.
        const later = Object.entries(now).filter(
          ([key, value]) => value !== draft[key as keyof Draft],
        )
        return { ...toDraft(saved), ...Object.fromEntries(later) }
      })
      setState('saved')
    } catch (error) {
      setState('idle')
      setError(error)
      if (error instanceof ApiError) showMistakes(error.fields)
    }
  }

  let status = ''
  if (isSaving) status = 'Saving…'
  else if (isDirty) status = 'You have unsaved changes'
  else if (state === 'saved') status = 'Preferences saved'

  return (
    <form
      className="profile-form"
      noValidate // The mistakes are shown below the fields instead.
      onSubmit={(event) => {
        event.preventDefault()
        void save()
      }}
    >
      <Completion profile={profile} draft={draft} />
      <div className="profile-columns">
        <div className="profile-column">
          <DietChoice
            diet={draft.diet}
            error={mistakes.diet}
            onChange={(diet) => change({ diet })}
          />
          <AllergyChoice
            allergens={draft.allergens}
            error={mistakes.allergens}
            onChange={(allergens) => change({ allergens })}
          />
        </div>
        <div className="profile-column">
          <DeliveryLocation draft={draft} mistakes={mistakes} onChange={change} />
          <BudgetChoice
            budget={draft.budget}
            error={mistakes.budget}
            onChange={(budget) => change({ budget })}
          />
        </div>
      </div>
      {error !== null && (
        <Notice tone="error">{errorText(error)} Your changes are not saved, but still here.</Notice>
      )}
      <div className="card save">
        <p role="status" className={isDirty && !isSaving ? 'save-dirty' : undefined}>
          {state === 'saved' && !isDirty && <Icon name="check" />}
          {status}
        </p>
        {isComplete && !isDirty && !isSaving && (
          <Link to="/" className="button button-secondary">
            <Icon name="chat" /> Ask Genie
          </Link>
        )}
        <button type="submit" className="button" disabled={isSaving} aria-busy={isSaving}>
          {isSaving && <span className="spinner" />}
          {isSaving ? 'Saving…' : 'Save preferences'}
        </button>
      </div>
    </form>
  )
}

/** What was not saved when the session ended. */
function readUnsaved(): Partial<Draft> {
  try {
    return JSON.parse(read('profile') ?? '{}') as Partial<Draft>
  } catch {
    return {}
  }
}
