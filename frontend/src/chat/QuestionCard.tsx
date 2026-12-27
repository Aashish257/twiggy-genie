import { useEffect, useRef } from 'react'
import type { Question } from '../api/types'
import ItemList from '../components/ItemList'

interface Props {
  question: Question
  /** Only the latest question can be answered. */
  isOpen: boolean
  isDisabled: boolean
  onAnswer: (answer: 'Yes' | 'No') => void
}

/** Asks whether to cancel an order. OrderReview and DoubleReview ask about placing one. */
export default function QuestionCard({ question, isOpen, isDisabled, onAnswer }: Props) {
  const heading = useRef<HTMLHeadingElement>(null)
  const isUnknown = question.may_have_happened

  useEffect(() => {
    // The heading, not a button: a second click or Enter must never approve the next question.
    if (isOpen) heading.current?.focus()
  }, [isOpen])

  const title = isUnknown ? 'Check what happened' : 'Cancel this order?'

  return (
    // Only the open question is a landmark, because older ones have the same name.
    <section
      className={`question ${isOpen ? 'question-open' : ''}`}
      aria-label={isOpen ? title : undefined}
    >
      <h3 ref={heading} tabIndex={-1}>
        {title}
      </h3>
      <p className="question-restaurant">{question.restaurant}</p>
      <ItemList items={question.items} total={question.total} />
      {isOpen && (
        <>
          <p className="question-note">
            {isUnknown
              ? 'The connection broke, so the result is unknown. Checking never does it twice.'
              : 'This cannot be undone.'}
          </p>
          <div className="question-buttons">
            <button
              type="button"
              className={isUnknown ? 'button' : 'button button-danger'}
              disabled={isDisabled}
              onClick={() => onAnswer('Yes')}
            >
              {isUnknown ? 'Check now' : 'Yes, cancel order'}
            </button>
            <button
              type="button"
              className="button button-secondary"
              disabled={isDisabled}
              onClick={() => onAnswer('No')}
            >
              Keep order
            </button>
          </div>
        </>
      )}
    </section>
  )
}
