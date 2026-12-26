import Notice from '../components/Notice'
import { useCountdown } from '../components/useCountdown'
import { formatWait } from '../format'
import type { Problem } from './state'
import type { Chat } from './useChat'

/** Says what went wrong with the last message, and offers what helps. */
export default function ChatProblem({ problem, chat }: { problem: Problem; chat: Chat }) {
  const seconds = useCountdown('until' in problem ? problem.until : null)

  const button = (text: string, onClick: () => void, isDisabled = false) => (
    <button
      type="button"
      className="button button-secondary"
      disabled={isDisabled}
      onClick={onClick}
    >
      {text}
    </button>
  )

  switch (problem.kind) {
    case 'rate_limited':
      return (
        <Notice tone="error">
          You have sent many messages.{' '}
          {seconds ? `You can write again in ${formatWait(seconds)}.` : 'You can write again now.'}
        </Notice>
      )
    case 'model_unavailable':
      return (
        <Notice
          tone="error"
          actions={
            problem.text &&
            button(
              seconds ? `Try again in ${formatWait(seconds)}` : 'Try again',
              () => chat.send({ message: problem.text }),
              seconds > 0,
            )
          }
        >
          Genie’s language model is not available. Your cart, “Review order” and your orders still
          work.
        </Notice>
      )
    case 'not_delivered':
      return (
        <Notice tone="error" actions={button('Send again', chat.retry)}>
          Your message did not reach Genie.
        </Notice>
      )
    case 'disconnected':
      return (
        <Notice tone="error" actions={button('Show the answer', chat.retry)}>
          The connection is lost. Genie may still have finished, and asking for the answer never
          repeats your message.
        </Notice>
      )
    case 'conversation_full':
      return (
        <Notice tone="error" actions={button('Start a new conversation', chat.startNew)}>
          This conversation is too long. Your cart stays as it is.
        </Notice>
      )
    case 'conversation_lost':
      return (
        <Notice>
          Genie no longer has your earlier conversation. Your cart and orders are still here. If you
          had just approved something, check your orders. Tell Genie about allergies and limits
          again.
        </Notice>
      )
    case 'unreachable':
      return (
        <Notice tone="error" actions={button('Try again', chat.reload)}>
          Your conversation could not be loaded.
        </Notice>
      )
    case 'other':
      return <Notice tone="error">{problem.text}</Notice>
  }
}
