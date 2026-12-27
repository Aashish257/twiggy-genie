import type { ReactNode } from 'react'
import Icon from '../components/Icon'
import Activity from './Activity'
import GenieMark from './GenieMark'
import Markdown from './Markdown'
import type { ChatMessage, Running } from './state'
import './chat.css'

interface Props {
  message: ChatMessage
  /** Null when Genie is not working on this message. */
  running: Running | null
  /** What belongs to the answer, such as a question. */
  children?: ReactNode
}

export default function AssistantMessage({ message, running, children }: Props) {
  const { text, steps, question, status, results } = message
  // For an unavailable model, a notice with a button already follows the messages.
  const isStopped = status !== null && status !== 'answered' && status !== 'model_unavailable'

  return (
    <article className="message message-assistant">
      <GenieMark />
      <h2 className="message-name">Genie</h2>
      <div className="message-body">
        <Activity steps={steps} running={running} isAnswered={text !== ''} />
        {/* A question or a placed order shows the same as its text, unless something went wrong. */}
        {((!question && !results?.order) || isStopped) &&
          text &&
          (isStopped ? (
            <div className="notice">
              <Icon name="alert" />
              <p className="notice-text message-text">{text}</p>
            </div>
          ) : (
            <Markdown text={text} />
          ))}
        {children}
      </div>
    </article>
  )
}
