import { useEffect, useState } from 'react'
import { errorText, request } from '../api/client'
import type { Profile } from '../api/types'
import Notice from '../components/Notice'
import ProfileForm from '../profile/ProfileForm'
import '../profile/profile.css'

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
    <div className="profile">
      <div className="page">
        <title>Your preferences · Twiggy Genie</title>
        <div className="profile-head">
          <h1>Your preferences</h1>
          <p className="lead">
            Genie suggests and orders only dishes that match your diet, leaves out the allergens you
            choose, stays within your budget and looks for restaurants that deliver to you.
          </p>
        </div>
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
            Loading your preferences…
          </p>
        )}
        {profile && <ProfileForm profile={profile} onSaved={setProfile} />}
      </div>
    </div>
  )
}
