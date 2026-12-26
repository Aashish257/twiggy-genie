import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import CartPanel from '../chat/CartPanel'
import ChatProblem from '../chat/ChatProblem'
import Composer from '../chat/Composer'
import QuestionCard from '../chat/QuestionCard'
import Steps from '../chat/Steps'
import type { ChatMessage } from '../chat/state'
import { useCart } from '../chat/useCart'
import { useChat } from '../chat/useChat'
import Dialog from '../components/Dialog'
import { useCountdown } from '../components/useCountdown'
import { count, rupees } from '../format'
import { read, write } from '../session/storage'

const SUGGESTIONS = [
  'Something spicy under ₹300',
  'A rice dish that arrives within 40 minutes',
  'What is in my cart?',
]

function hasOrdered({ steps }: ChatMessage): boolean {
  return steps.some(({ tool, isDone, code }) => tool === 'place_order' && isDone && !code)
}

export default function ChatPage() {
  const [draft, setDraft] = useState(() => read('draft') ?? '')
  const [isCartOpen, setIsCartOpen] = useState(false)
  const markOutdated = useRef(() => {})
  const scroll = useRef<HTMLDivElement>(null)

  const saveDraft = useCallback((text: string) => {
    write('draft', text)
    setDraft(text)
  }, [])

  const cart = useCart(() => markOutdated.current())
  const chat = useChat({ onCartChange: cart.refresh, onReturn: saveDraft })
  const { messages, running, problem, question } = chat

  useEffect(() => {
    markOutdated.current = chat.markOutdated
  })

  useEffect(() => {
    // After the browser has moved the focus to a new question.
    const frame = requestAnimationFrame(() => {
      if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
    })
    return () => cancelAnimationFrame(frame)
  }, [messages, problem])

  const wait = useCountdown(problem?.kind === 'rate_limited' ? problem.until : null)
  const isBusy = running !== null || chat.isLoading
  const isBlocked =
    isBusy ||
    wait > 0 ||
    ['conversation_full', 'disconnected', 'unreachable'].includes(problem?.kind ?? '')
  const items = cart.cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0

  function sendMessage(message: string) {
    chat.send({ message })
  }

  function review() {
    setIsCartOpen(false)
    chat.send({ action: 'review_order' })
  }

  const panel = <CartPanel control={cart} isChatBusy={isBlocked} onReview={review} />

  return (
    <div className="chat-page">
      <title>Chat · Twiggy Genie</title>
      <section className="chat" aria-label="Chat with Genie">
        <div className="chat-scroll" ref={scroll}>
          <div className="chat-head">
            <h1 className="visually-hidden">Chat</h1>
            {messages.length > 0 && (
              <button
                type="button"
                className="button-quiet"
                disabled={isBusy}
                onClick={chat.startNew}
              >
                New conversation
              </button>
            )}
          </div>
          {chat.isLoading && (
            <p className="loading" role="status">
              Loading your conversation…
            </p>
          )}
          {!chat.isLoading && messages.length === 0 && problem?.kind !== 'unreachable' && (
            <div className="welcome">
              <h2>What would you like to eat?</h2>
              <p>
                Genie finds dishes that fit your diet, allergies and budget. Nothing is ordered
                before you approve it.
              </p>
              <ul>
                {SUGGESTIONS.map((text) => (
                  <li key={text}>
                    <button
                      type="button"
                      className="suggestion"
                      disabled={isBlocked}
                      onClick={() => sendMessage(text)}
                    >
                      {text}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div role="log" aria-label="Conversation" className="messages">
            {messages.map((message) => {
              const isRunning = running?.id === message.id
              const isOpen = question !== null && message.question === question
              return (
                <article key={message.id} className={`message message-${message.role}`}>
                  <h2 className="visually-hidden">
                    {message.role === 'user' ? 'You' : 'Genie'}
                  </h2>
                  <Steps steps={message.steps} isRunning={isRunning} />
                  {isRunning && (running.isThinking || running.isReconnecting) && (
                    <p className="thinking">
                      {running.isReconnecting ? 'Connection lost. Reconnecting…' : 'Thinking…'}
                    </p>
                  )}
                  {message.question ? (
                    <QuestionCard
                      question={message.question}
                      isOpen={isOpen}
                      isOutdated={chat.isOutdated}
                      isDisabled={isBlocked || cart.isBusy}
                      onAnswer={sendMessage}
                      onReview={review}
                    />
                  ) : (
                    message.text && <p className="message-text">{message.text}</p>
                  )}
                  {!message.question && hasOrdered(message) && (
                    <p>
                      <Link to="/orders">Track your order</Link>
                    </p>
                  )}
                </article>
              )
            })}
          </div>
          {problem && <ChatProblem problem={problem} chat={chat} />}
        </div>
        <div className="chat-foot">
          {items > 0 && (
            <button type="button" className="cart-bar" onClick={() => setIsCartOpen(true)}>
              <span>{count(items, 'item')}</span>
              <span className="amount">{rupees(cart.cart!.total)}</span>
              <span>View cart</span>
            </button>
          )}
          <Composer
            draft={draft}
            onDraft={saveDraft}
            isDisabled={isBlocked}
            onSend={(text) => {
              saveDraft('')
              sendMessage(text)
            }}
          />
        </div>
      </section>
      <aside className="cart-side" aria-label="Cart">
        <h2>Your cart</h2>
        {panel}
      </aside>
      {isCartOpen && (
        <Dialog title="Your cart" className="sheet" onClose={() => setIsCartOpen(false)}>
          <div className="sheet-head">
            <h2>Your cart</h2>
            <button type="button" className="button-quiet" onClick={() => setIsCartOpen(false)}>
              Close
            </button>
          </div>
          {panel}
        </Dialog>
      )}
    </div>
  )
}
