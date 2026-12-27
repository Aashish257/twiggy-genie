import type { ReactNode } from 'react'
import Icon from './Icon'

interface Props {
  tone?: 'info' | 'success' | 'error'
  children: ReactNode
  /** Buttons that solve the problem. */
  actions?: ReactNode
}

export default function Notice({ tone = 'info', children, actions }: Props) {
  return (
    <div className={`notice notice-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <Icon name={tone === 'success' ? 'check' : 'alert'} />
      <div className="notice-text">{children}</div>
      {actions && <div className="notice-actions">{actions}</div>}
    </div>
  )
}
