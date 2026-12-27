import type { ReactNode } from 'react'
import { Link } from 'react-router'
import Icon from '../components/Icon'
import { useCountdown } from '../components/useCountdown'
import { formatWait } from '../format'
import Recovery from './Recovery'
import type { Problem } from './state'
import type { Chat } from './useChat'

interface Props {
  problem: Problem
  chat: Pick<Chat, 'retry' | 'reload' | 'startNew'>
  /** There is something in the cart. */
  hasItems: boolean
  /** Nothing can be sent now. */
  isBlocked: boolean
  onReview: () => void
}

/** Says what went wrong with the last message, and offers what helps. */
export default function ChatProblem(props: Props) {
  const { problem, chat, hasItems, isBlocked, onReview } = props
  const seconds = useCountdown('until' in problem ? problem.until : null)

  const button = (text: ReactNode, onClick: () => void, isDisabled = false) => (
    <button type="button" className="button" disabled={isDisabled} onClick={onClick}>
      {text}
    </button>
  )
  const orders = (
    <Link className="button button-secondary" to="/orders">
      <Icon name="orders" /> See my orders
    </Link>
  )
  // These need no language model. The cart itself is always beside or below the messages.
  const shop = (
    <>
      {hasItems && (
        <button
          type="button"
          className="button button-secondary"
          disabled={isBlocked}
          onClick={onReview}
        >
          Review order
        </button>
      )}
      {orders}
    </>
  )

  switch (problem.kind) {
    case 'rate_limited':
      return (
        <Recovery title="You have sent many messages." actions={shop}>
          {seconds ? `You can write again in ${formatWait(seconds)}.` : 'You can write again now.'}
        </Recovery>
      )
    case 'model_unavailable':
      return (
        <Recovery
          title="Genie cannot answer right now."
          actions={
            <>
              {!problem.mayHaveChanged &&
                button(
                  seconds ? `Try again in ${formatWait(seconds)}` : 'Try again',
                  chat.retry,
                  seconds > 0,
                )}
              {shop}
            </>
          }
        >
          The language model is not available.{' '}
          {problem.mayHaveChanged
            ? 'Genie may already have changed your cart, so your message is not sent again.' +
              ' Look at your cart, and then write only what is still missing.'
            : 'Your cart and your orders still work.'}
        </Recovery>
      )
    case 'not_delivered':
      return (
        <Recovery title="Not sent." actions={button('Send again', chat.retry)}>
          Your message did not reach Genie.
        </Recovery>
      )
    case 'disconnected':
      return (
        <Recovery
          title="The connection is lost."
          actions={
            <>
              {button('Show the answer', chat.retry)}
              {orders}
            </>
          }
        >
          Genie may still have finished, and asking for the answer never repeats your message.
        </Recovery>
      )
    case 'conversation_full':
      return (
        <Recovery
          title="This conversation is too long."
          actions={button('Start a new conversation', chat.startNew)}
        >
          Your cart stays as it is.
        </Recovery>
      )
    case 'conversation_lost':
      return (
        <Recovery isInfo title="Genie no longer has your earlier conversation." actions={orders}>
          Your cart and orders are still here. If you had just approved something, check your orders.
          Tell Genie about allergies and limits again.
        </Recovery>
      )
    case 'unreachable':
      return (
        <Recovery
          title="Your conversation could not be loaded."
          actions={button('Try again', chat.reload)}
        >
          Your cart and orders are not affected.
        </Recovery>
      )
    case 'other':
      return (
        <Recovery title="That did not work." actions={orders}>
          {problem.text}
        </Recovery>
      )
  }
}
