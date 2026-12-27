import { useEffect, useRef, useState } from 'react'
import { toLocalTime } from '../api/client'
import type { Question } from '../api/types'
import Icon from '../components/Icon'
import ItemList from '../components/ItemList'
import { useCountdown } from '../components/useCountdown'
import { count, formatTime, rupees } from '../format'
import './order-review.css'

interface Props {
  question: Question
  /** Only the latest question can be answered. */
  isOpen: boolean
  /** The approval is on its way, and the server has not answered yet. */
  isSending: boolean
  /** The cart or the address is no longer the one shown here. */
  isOutdated: boolean
  isDisabled: boolean
  onAnswer: (answer: 'Yes' | 'No') => void
  onReview: () => void
}

/**
 * An order that one approval places. It only asks: the server decides whether the approval is
 * still valid, and nothing here says that something was ordered.
 */
export default function OrderReview(props: Props) {
  const { question, isOpen, isSending, isOutdated, isDisabled, onAnswer, onReview } = props
  const heading = useRef<HTMLHeadingElement>(null)
  // After a lost answer, checking must stay possible, however long it takes.
  const isUnknown = question.may_have_happened
  const [expiresAt] = useState(() =>
    question.expires_at && !isUnknown ? toLocalTime(question.expires_at) : null,
  )
  const deadline = isOpen ? expiresAt : null
  const isExpired = useCountdown(deadline) === 0 && deadline !== null
  const canApprove = !isExpired && (!isOutdated || isUnknown)

  useEffect(() => {
    // The heading, not a button: a second click or Enter must never approve anything.
    if (isOpen) heading.current?.focus()
  }, [isOpen])

  const title = isUnknown ? 'Check what happened' : 'Check your order'
  let status = 'Waiting for your approval'
  if (isSending) status = 'Sending your approval'
  else if (!isOpen) status = 'No longer active'
  else if (isUnknown) status = 'Result unknown'
  else if (!canApprove) status = isExpired ? 'Expired' : 'Out of date'

  const isLive = isOpen || isSending
  let approve = isUnknown ? 'Check now' : `Confirm & place order · ${rupees(question.total)}`
  if (isSending) approve = 'Sending your approval…'

  return (
    // Only the live review is a landmark, because older ones have the same name.
    <section
      className={`order-review ${isLive ? 'order-review-live' : ''}`}
      aria-label={isLive ? title : undefined}
    >
      <header>
        <h3 ref={heading} tabIndex={-1}>
          {title}
        </h3>
        <span className="badge">
          {isLive && <Icon name={canApprove && !isUnknown ? 'wait' : 'alert'} />}
          {status}
        </span>
      </header>
      <p className="review-restaurant">
        <Icon name="shop" />
        {question.restaurant}
      </p>
      <div className="review-items">
        <ItemList items={question.items} total={question.total} />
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
        <div className="review-note" role="status">
          {isSending ? (
            <p>Your order is placed only when Genie confirms it below.</p>
          ) : isUnknown ? (
            <p>The connection broke, so the result is unknown. Checking never orders twice.</p>
          ) : (
            <>
              <p>
                <strong>Nothing has been ordered yet.</strong>
              </p>
              {isExpired ? (
                <p>This preview has expired. Review your order again to continue.</p>
              ) : isOutdated ? (
                <p>Your cart or address has changed since this preview. Review your order again.</p>
              ) : (
                expiresAt !== null && (
                  <p>You can confirm until {formatTime(new Date(expiresAt).toISOString())}.</p>
                )
              )}
            </>
          )}
        </div>
      )}
      {isLive && (
        <div className="review-buttons">
          {canApprove || isSending ? (
            <button
              type="button"
              className="button"
              disabled={isDisabled || isSending}
              aria-busy={isSending}
              onClick={() => onAnswer('Yes')}
            >
              {isSending ? <span className="spinner" /> : <Icon name="check" />}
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
      )}
    </section>
  )
}
