import type { ReactNode } from 'react'
import Icon from '../components/Icon'
import './recovery.css'

interface Props {
  title: string
  /** Something that is only good to know, and not a failure. */
  isInfo?: boolean
  children: ReactNode
  /** What helps. The first one is the most important. */
  actions?: ReactNode
}

/** Says what went wrong, what is still safe, and what the user can do now. */
export default function Recovery({ title, isInfo = false, children, actions }: Props) {
  return (
    <section className={`recovery ${isInfo ? 'recovery-info' : ''}`}>
      <span className="recovery-mark">
        <Icon name="alert" />
      </span>
      {/* Without the buttons, because a countdown on one would be read out every second. */}
      <div className="recovery-text" role={isInfo ? 'status' : 'alert'}>
        <h3>{title}</h3>
        <p>{children}</p>
      </div>
      {actions && <div className="recovery-actions">{actions}</div>}
    </section>
  )
}
