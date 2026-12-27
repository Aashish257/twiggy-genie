import { useEffect, useRef } from 'react'
import Icon from '../components/Icon'

const MAX_LENGTH = 1000

interface Props {
  draft: string
  onDraft: (text: string) => void
  isDisabled: boolean
  onSend: (text: string) => void
}

export default function Composer({ draft, onDraft, isDisabled, onSend }: Props) {
  const input = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    // Grow with the text, up to the limit in the styles.
    const element = input.current!
    element.style.height = 'auto'
    element.style.height = `${element.scrollHeight + 2}px`
  }, [draft])

  function submit() {
    const text = draft.trim()
    if (text && !isDisabled) onSend(text)
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        submit()
      }}
    >
      <div className="composer">
        <textarea
          ref={input}
          rows={1}
          aria-label="Message to Genie"
          aria-describedby="composer-keys"
          placeholder="Message Genie"
          maxLength={MAX_LENGTH}
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            // While composing, for example in Hindi, Enter accepts a suggestion.
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit()
            }
          }}
        />
        <button type="submit" className="button send" disabled={isDisabled || !draft.trim()}>
          <Icon name="send" />
          <span className="visually-hidden">Send</span>
        </button>
      </div>
      <p id="composer-keys" className="composer-keys">
        Enter to send, Shift + Enter for a new line
      </p>
    </form>
  )
}
