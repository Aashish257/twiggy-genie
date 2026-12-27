import { useId } from 'react'
import type { ComponentProps, ReactNode } from 'react'
import Icon from './Icon'

interface Props extends ComponentProps<'input'> {
  label: string
  hint?: ReactNode
  error?: string
  /** Shown inside the input, at its start. */
  icon?: ComponentProps<typeof Icon>['name']
  /** A short text inside the input, at its start, such as "₹". The label has to say it too. */
  unit?: string
  /** A button inside the input, at its end. */
  action?: ReactNode
}

export default function Field({ label, hint, error, icon, unit, action, ...props }: Props) {
  const id = useId()
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ')
  const input = (
    <input
      id={id}
      aria-describedby={describedBy || undefined}
      aria-invalid={error ? true : undefined}
      {...props}
    />
  )
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {icon || unit || action ? (
        <div className="field-control">
          {icon && <Icon name={icon} />}
          {unit && (
            <span className="field-unit" aria-hidden="true">
              {unit}
            </span>
          )}
          {input}
          {action}
        </div>
      ) : (
        input
      )}
      {hint && (
        <p id={`${id}-hint`} className="hint">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {error}
        </p>
      )}
    </div>
  )
}
