import type { ReactNode } from 'react'
import Logo from './Logo'
import './auth.css'

/** The form beside a food photo, or below it on a phone. */
export default function AuthLayout({ children }: { children: ReactNode }) {
  // The form comes first, so that the keyboard and screen readers reach it first.
  return (
    <div className="auth">
      <main className="auth-main">
        <div className="auth-content">{children}</div>
      </main>
      <aside className="auth-brand" aria-label="About Twiggy Genie">
        <Logo />
        <div className="auth-intro">
          <p className="auth-slogan">
            Craving something? <span>Just ask Genie.</span>
          </p>
          <p className="auth-about">
            Discover meals, personalize your choices and order through a conversation.
          </p>
        </div>
      </aside>
    </div>
  )
}
