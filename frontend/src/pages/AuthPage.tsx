import { useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { ApiError, errorText, request } from '../api/client'
import type { TokenResponse } from '../api/types'
import Field from '../components/Field'
import Logo from '../components/Logo'
import Notice from '../components/Notice'
import { useCountdown } from '../components/useCountdown'
import { formatWait } from '../format'
import { signIn, useSession } from '../session/session'

const MIN_PASSWORD = 12

/** Logs a user in, or creates an account and then logs in. */
export default function AuthPage({ isSignup = false }: { isSignup?: boolean }) {
  const { session, hasEnded } = useSession()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isVisible, setIsVisible] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [blockedUntil, setBlockedUntil] = useState<number | null>(null)
  const wait = useCountdown(blockedUntil)

  if (session) {
    // A new user first has to say what they can eat.
    const from = (location.state as { from?: string } | null)?.from ?? '/'
    return <Navigate to={isSignup ? '/profile' : from} replace />
  }

  const fields = error instanceof ApiError ? error.fields : {}

  async function submit() {
    setIsBusy(true)
    setError(null)
    try {
      const path = isSignup ? '/auth/signup' : '/auth/login'
      const body = { email, password }
      signIn(await request<TokenResponse>(path, { method: 'POST', body }), email)
    } catch (error) {
      if (error instanceof ApiError && error.retryAfter) {
        setBlockedUntil(Date.now() + error.retryAfter * 1000)
      }
      setError(error)
      setIsBusy(false)
    }
  }

  const title = isSignup ? 'Create your account' : 'Log in'
  return (
    <main className="auth">
      <title>{`${title} · Twiggy Genie`}</title>
      <Logo />
      <form
        className="card"
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        <h1>{title}</h1>
        {hasEnded && !error && (
          <Notice>Your session has ended. Log in again to continue where you were.</Notice>
        )}
        {error !== null && (
          <Notice tone="error">
            {wait > 0 ? `Too many attempts. Try again in ${formatWait(wait)}.` : errorText(error)}
          </Notice>
        )}
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          required
          value={email}
          error={fields.email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Field
          label="Password"
          type={isVisible ? 'text' : 'password'}
          autoComplete={isSignup ? 'new-password' : 'current-password'}
          required
          minLength={isSignup ? MIN_PASSWORD : undefined}
          maxLength={128}
          hint={isSignup ? `At least ${MIN_PASSWORD} characters` : undefined}
          value={password}
          error={fields.password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <label className="choice">
          <input
            type="checkbox"
            checked={isVisible}
            onChange={(event) => setIsVisible(event.target.checked)}
          />
          Show password
        </label>
        <button type="submit" className="button button-wide" disabled={isBusy || wait > 0}>
          {isBusy ? 'Please wait…' : title}
        </button>
      </form>
      <p>
        {isSignup ? 'Already have an account? ' : 'New here? '}
        <Link to={isSignup ? '/login' : '/signup'} state={location.state}>
          {isSignup ? 'Log in' : 'Create an account'}
        </Link>
      </p>
    </main>
  )
}
