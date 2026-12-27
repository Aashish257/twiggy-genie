import { useEffect, useRef, useState } from 'react'
import { toLocalTime } from '../api/client'
import type { Question } from '../api/types'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { useCountdown } from '../components/useCountdown'
import { count, formatTime, rupees } from '../format'
import ApprovalSteps from './ApprovalSteps'
import './order-review.css'
import './double-review.css'

/** Longer than the pause within a double click. */
const FINAL_PAUSE_MS = 800

interface Props {
  question: Question
  /** Only the latest question can be answered. */
  isOpen: boolean
  /** The approval is on its way, and the server has not answered yet. */
  isSending: boolean
  /** The cart or the address is no longer the one shown here. */
  isOutdated: boolean
  isDisabled: boolean
  /** The server has accepted this approval, so it is history. */
  isAccepted?: boolean
  onAnswer: (answer: 'Yes' | 'No') => void
  onReview: () => void
}

/**
 * One of the two approvals of an order above ₹2,000. The server decides which one it is: the
 * final one exists only after it has accepted the first and made a new confirmation. Each is a
 * card of its own, so nothing here can move from one to the other.
 */
export default function DoubleReview(props: Props) {
  const { question, isOpen, isSending, isOutdated, isDisabled, isAccepted } = props
  const { onAnswer, onReview } = props
  const heading = useRef<HTMLHeadingElement>(null)
  const isFinal = question.step === question.total_steps
  const [isPaused, setIsPaused] = useState(isFinal)
  // After a lost answer, checking must stay possible, however long it takes.
  const isUnknown = question.may_have_happened
  const [expiresAt] = useState(() =>
    question.expires_at && !isUnknown ? toLocalTime(question.expires_at) : null,
  )
  const isExpired = useCountdown(isOpen ? expiresAt : null) === 0 && expiresAt !== null
  const canApprove = !isExpired && (!isOutdated || isUnknown)
  const isLive = isOpen || isSending

  useEffect(() => {
    // The heading, not a button: a second click or Enter must never approve the next step.
    if (isOpen) heading.current?.focus()
  }, [isOpen])

  useEffect(() => {
    // The final button can appear right under a finger that is still clicking the first one.
    const timer = setTimeout(() => setIsPaused(false), FINAL_PAUSE_MS)
    return () => clearTimeout(timer)
  }, [])

  let title = isFinal ? 'Final order approval' : 'Review your order'
  if (isUnknown) title = 'Check what happened'

  let status: string | null = null
  if (isSending) status = 'Sending your approval'
  else if (isAccepted) status = isFinal ? 'Order placed' : 'First approval completed'
  else if (!isOpen) status = 'No longer active'
  else if (isUnknown) status = 'Result unknown'
  else if (!canApprove) status = isExpired ? 'Expired' : 'Out of date'

  let approve = isFinal ? `Place order · ${rupees(question.total)}` : 'Continue to final approval'
  if (isUnknown) approve = 'Check now'
  if (isSending) approve = 'Sending your approval…'

  return (
    // Only the live review is a landmark, because older ones have the same name.
    <section
      className={`order-review double-review ${isLive ? 'order-review-live' : 'double-old'} ${isFinal ? 'double-final' : ''}`}
      aria-label={isLive ? title : undefined}
    >
      {isLive && <ApprovalSteps current={question.step} />}
      <header>
        <div>
          <p className="double-step">
            Step {question.step} of {question.total_steps}
          </p>
          <h3 ref={heading} tabIndex={-1}>
            {title}
          </h3>
        </div>
        {status && (
          <span className={`badge ${isAccepted ? 'double-accepted' : ''}`}>
            {isAccepted && <Icon name="check" />}
            {isLive && <Icon name={isSending ? 'wait' : 'alert'} />}
            {status}
          </span>
        )}
      </header>
      {isLive && (
        <div className="double-note" role="status">
          <Icon name={isFinal && canApprove && !isUnknown ? 'check' : 'alert'} />
          <Note
            isFinal={isFinal}
            isSending={isSending}
            isUnknown={isUnknown}
            isExpired={isExpired}
            isOutdated={isOutdated}
          />
        </div>
      )}
      <p className="review-restaurant">
        <Icon name="shop" />
        {question.restaurant}
      </p>
      <div className="review-items">
        <ItemList items={question.items} total={question.total} hasUnitPrices />
      </div>
      <dl className="review-facts">
        <div>
          <Icon name="pin" />
          <dt>Deliver to</dt>
          <dd>{question.address}</dd>
        </div>
        <div>
          <Icon name="scooter" />
          <dt>Estimated delivery time</dt>
          <dd>{count(question.eta_minutes, 'minute')}</dd>
        </div>
      </dl>
      {isLive && (
        <>
          <div className="review-buttons">
            {canApprove || isSending ? (
              <button
                type="button"
                className="button"
                disabled={isDisabled || isSending || isPaused}
                aria-busy={isSending}
                onClick={() => onAnswer('Yes')}
              >
                {isSending && <span className="spinner" />}
                {approve}
              </button>
            ) : (
              <button type="button" className="button" disabled={isDisabled} onClick={onReview}>
                Review again
              </button>
            )}
            <button
              type="button"
              className="button button-secondary"
              disabled={isDisabled || isSending}
              onClick={() => onAnswer('No')}
            >
              Not now
            </button>
          </div>
          {expiresAt !== null && canApprove && !isSending && (
            <p className="hint">
              You can approve this until {formatTime(new Date(expiresAt).toISOString())}.
            </p>
          )}
        </>
      )}
    </section>
  )
}

type NoteProps = Record<'isFinal' | 'isSending' | 'isUnknown' | 'isExpired' | 'isOutdated', boolean>

function Note({ isFinal, isSending, isUnknown, isExpired, isOutdated }: NoteProps) {
  let title = isFinal ? 'First approval completed' : 'This order is above ₹2,000'
  let text = isFinal
    ? 'Nothing has been ordered yet. This is the last step: “Place order” places the order.'
    : 'To prevent an expensive mistake, it needs two approvals. Continuing does not place the order.'
  if (isSending) {
    title = 'Waiting for the server'
    text = isFinal
      ? 'Your order is placed only when Genie confirms it below.'
      : 'This does not place the order. Your final approval comes next.'
  } else if (isUnknown) {
    title = 'The connection broke, so the result is unknown'
    text = isFinal
      ? 'Checking never orders twice.'
      : 'Checking your first approval does not place the order.'
  } else if (isExpired) {
    title = 'This preview has expired'
    text = 'Nothing has been ordered. Review your order again to continue.'
  } else if (isOutdated) {
    title = 'Your cart or address has changed'
    text = 'Nothing has been ordered. Review your order again, starting with the first approval.'
  }
  return (
    <p>
      <strong>{title}</strong> {text}
    </p>
  )
}
