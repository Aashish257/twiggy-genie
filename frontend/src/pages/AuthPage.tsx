import { useRef, useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { ApiError, errorText, request } from '../api/client'
import type { TokenResponse } from '../api/types'
import AuthLayout from '../components/AuthLayout'
import Field from '../components/Field'
import Icon from '../components/Icon'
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
  /** What is wrong with each field. */
  const [fields, setFields] = useState<{ email?: string; password?: string }>({})
  const [blockedUntil, setBlockedUntil] = useState<number | null>(null)
  const wait = useCountdown(blockedUntil)
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

  if (session) {
    // A new user first has to say what they can eat.
    const from = (location.state as { from?: string } | null)?.from ?? '/'
    return <Navigate to={isSignup ? '/profile' : from} replace />
  }

  // The backend counts characters like this too, for example an emoji as one.
  const isLongEnough = [...password].length >= MIN_PASSWORD

  function findMistakes(): typeof fields {
    const mistakes: typeof fields = {}
    if (!email) mistakes.email = 'Enter your email address'
    else if (!emailInput.current!.validity.valid) {
      mistakes.email = 'Enter a full email address, like name@example.com'
    }
    if (!password) mistakes.password = isSignup ? 'Choose a password' : 'Enter your password'
    else if (isSignup && !isLongEnough) {
      mistakes.password = `Use at least ${MIN_PASSWORD} characters`
    }
    return mistakes
  }

  function showMistakes(mistakes: typeof fields) {
    setFields(mistakes)
    const first = mistakes.email ? emailInput : passwordInput
    first.current!.focus()
  }

  async function submit() {
    setError(null)
    const mistakes = findMistakes()
    if (mistakes.email || mistakes.password) {
      showMistakes(mistakes)
      return
    }
    setFields({})
    setIsVisible(false)
    setIsBusy(true)
    try {
      const path = isSignup ? '/auth/signup' : '/auth/login'
      const body = { email, password }
      signIn(await request<TokenResponse>(path, { method: 'POST', body }), email)
    } catch (error) {
      setIsBusy(false)
      if (error instanceof ApiError && (error.fields.email || error.fields.password)) {
        showMistakes(error.fields)
        return
      }
      setError(error)
      if (error instanceof ApiError && error.retryAfter) {
        setBlockedUntil(Date.now() + error.retryAfter * 1000)
      } else if (error instanceof ApiError && error.status === 401) {
        passwordInput.current!.focus()
      }
    }
  }

  const name = isSignup ? 'Create account' : 'Log in'
  const isLimited = error instanceof ApiError && error.retryAfter !== null
  let buttonText = name
  if (isBusy) buttonText = isSignup ? 'Creating your account…' : 'Logging in…'
  else if (wait > 0) buttonText = `Try again in ${formatWait(wait)}`

  return (
    <AuthLayout>
      <title>{`${name} · Twiggy Genie`}</title>
      <div>
        <h1>{isSignup ? 'Create your account' : 'Welcome back'}</h1>
        <p className="lead">
          {isSignup
            ? 'Then tell Genie what you like to eat.'
            : 'Log in to order your next meal.'}
        </p>
      </div>
      <form
        className="auth-form"
        noValidate // The mistakes are shown below the fields instead.
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        {hasEnded && error === null && (
          <Notice>Your session has ended. Log in again to continue where you were.</Notice>
        )}
        {error !== null && (!isLimited || wait > 0) && (
          // The countdown is on the button, because an alert is read out at every change.
          <Notice tone="error">
            {isLimited && error.status === 429 ? 'Too many attempts. Please wait.' : errorText(error)}
          </Notice>
        )}
        <Field
          ref={emailInput}
          label="Email"
          icon="mail"
          type="email"
          autoComplete="email"
          autoCapitalize="none"
          required
          value={email}
          error={fields.email}
          onChange={(event) => {
            setEmail(event.target.value)
            setFields({ ...fields, email: undefined })
          }}
        />
        <Field
          ref={passwordInput}
          label="Password"
          icon="lock"
          type={isVisible ? 'text' : 'password'}
          autoComplete={isSignup ? 'new-password' : 'current-password'}
          autoCapitalize="none"
          spellCheck={false}
          required
          maxLength={128}
          hint={
            isSignup &&
            !fields.password && (
              <span className={isLongEnough ? 'hint-met' : undefined}>
                {isLongEnough && <Icon name="check" />}
                At least {MIN_PASSWORD} characters
              </span>
            )
          }
          value={password}
          error={fields.password}
          onChange={(event) => {
            setPassword(event.target.value)
            setFields({ ...fields, password: undefined })
          }}
          action={
            <button
              type="button"
              className="field-action"
              aria-label="Show password"
              aria-pressed={isVisible}
              title={isVisible ? 'Hide password' : 'Show password'}
              onClick={() => setIsVisible(!isVisible)}
            >
              <Icon name={isVisible ? 'eyeOff' : 'eye'} />
            </button>
          }
        />
        <button
          type="submit"
          className="button button-wide"
          disabled={isBusy || wait > 0}
          aria-busy={isBusy}
        >
          {isBusy && <span className="spinner" />}
          {buttonText}
        </button>
      </form>
      <p className="auth-switch">
        {isSignup ? 'Already have an account? ' : 'New to Twiggy Genie? '}
        <Link to={isSignup ? '/login' : '/signup'} state={location.state}>
          {isSignup ? 'Log in' : 'Create an account'}
        </Link>
      </p>
    </AuthLayout>
  )
}
