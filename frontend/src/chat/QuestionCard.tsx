import { useEffect, useRef } from 'react'
import type { Question } from '../api/types'
import ItemList from '../components/ItemList'
import { rupees } from '../format'

interface Props {
  question: Question
  /** Only the latest question can be answered. */
  isOpen: boolean
  isOutdated: boolean
  isDisabled: boolean
  onAnswer: (answer: 'Yes' | 'No') => void
  onReview: () => void
}

export default function QuestionCard(props: Props) {
  const { question, isOpen, isOutdated, isDisabled, onAnswer, onReview } = props
  const heading = useRef<HTMLHeadingElement>(null)
  const isOrder = question.action === 'order'
  const isLast = question.step === question.total_steps

  useEffect(() => {
    // The heading, not a button: a second click or Enter must never approve the next question.
    if (isOpen) heading.current?.focus()
  }, [isOpen])

  let title = isOrder ? 'Check your order' : 'Cancel this order?'
  if (question.may_have_happened) title = 'Check what happened'

  let approve = 'Yes, cancel order'
  if (isOrder) approve = isLast ? `Place order · ${rupees(question.total)}` : 'Yes, continue'
  if (question.may_have_happened) approve = 'Check now'

  return (
    <section className={`question ${isOpen ? 'question-open' : ''}`} aria-label={title}>
      <header>
        <h3 ref={heading} tabIndex={-1}>
          {title}
        </h3>
        {question.total_steps > 1 && (
          <span className="badge">
            Question {question.step} of {question.total_steps}
          </span>
        )}
      </header>
      <p className="question-restaurant">{question.restaurant}</p>
      <ItemList items={question.items} total={question.total} />
      {isOrder && (
        <dl className="facts">
          <div>
            <dt>Deliver to</dt>
            <dd>{question.address}</dd>
          </div>
          <div>
            <dt>Estimated delivery</dt>
            <dd>{question.eta_minutes} minutes</dd>
          </div>
        </dl>
      )}
      {isOpen && (
        <>
          <p className="question-note">
            {question.may_have_happened
              ? 'The connection broke, so the result is unknown. Checking never does it twice.'
              : isOrder
                ? question.total_steps > 1
                  ? 'This order is above ₹2,000, so you confirm it twice. Nothing is ordered yet.'
                  : 'Nothing is ordered yet.'
                : 'This cannot be undone.'}
          </p>
          {isOutdated ? (
            <div className="question-buttons">
              <p>You changed your cart, so this preview is no longer right.</p>
              <button type="button" className="button" disabled={isDisabled} onClick={onReview}>
                Review again
              </button>
            </div>
          ) : (
            <div className="question-buttons">
              <button
                type="button"
                className={isOrder || question.may_have_happened ? 'button' : 'button button-danger'}
                disabled={isDisabled}
                onClick={() => onAnswer('Yes')}
              >
                {approve}
              </button>
              <button
                type="button"
                className="button button-secondary"
                disabled={isDisabled}
                onClick={() => onAnswer('No')}
              >
                {isOrder ? 'Not now' : 'Keep order'}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
