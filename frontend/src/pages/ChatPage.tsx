import { useCallback, useEffect, useRef, useState } from 'react'
import type { ComponentProps } from 'react'
import { flushSync } from 'react-dom'
import AnswerResults from '../chat/AnswerResults'
import AssistantMessage from '../chat/AssistantMessage'
import { countItems, isStale } from '../chat/cart'
import CartPanel from '../chat/CartPanel'
import ChatProblem from '../chat/ChatProblem'
import Composer from '../chat/Composer'
import DoubleReview from '../chat/DoubleReview'
import OrderPlaced from '../chat/OrderPlaced'
import OrderReview from '../chat/OrderReview'
import QuestionCard from '../chat/QuestionCard'
import Welcome from '../chat/Welcome'
import type { ChatMessage } from '../chat/state'
import { useAddressChange } from '../chat/useAddressChange'
import { useCart } from '../chat/useCart'
import { useChat } from '../chat/useChat'
import Dialog from '../components/Dialog'
import Icon from '../components/Icon'
import { useCountdown } from '../components/useCountdown'
import { count, rupees } from '../format'
import { read, write } from '../session/storage'

/** Nearer to the end than this, new messages scroll into view. */
const NEAR_END_PX = 48

/** An order above ₹2,000 needs two approvals. */
function OrderQuestion({ isAccepted, ...props }: ComponentProps<typeof DoubleReview>) {
  return props.question.total_steps > 1 ? (
    <DoubleReview {...props} isAccepted={isAccepted} />
  ) : (
    <OrderReview {...props} />
  )
}

/** The server makes the second question only after it has accepted the first approval. */
function hasAccepted(answer: ChatMessage | undefined): boolean {
  return answer !== undefined && (answer.question?.step === 2 || Boolean(answer.results?.order))
}

/** The approval came too late, or for something that has changed. */
function isRefused({ steps, status }: ChatMessage): boolean {
  return (
    status === 'answered' &&
    steps.some(({ tool, code }) => tool === 'place_order' && code?.startsWith('confirmation_'))
  )
}

export default function ChatPage() {
  const [draft, setDraft] = useState(() => read('draft') ?? '')
  const [isCartOpen, setIsCartOpen] = useState(false)
  const markOutdated = useRef(() => {})
  const scroll = useRef<HTMLDivElement>(null)
  // Someone who has scrolled up to read is not pulled down by every new step.
  const isAtEnd = useRef(true)
  const lastTop = useRef(0)
  const lastHeight = useRef(0)

  const saveDraft = useCallback((text: string) => {
    write('draft', text)
    setDraft(text)
  }, [])

  const cart = useCart(() => markOutdated.current())
  const chat = useChat({ onCartChange: cart.refresh, onReturn: saveDraft })
  const { messages, running, problem, question } = chat
  const isElsewhere = useAddressChange(question)
  const isCartStale = !cart.isLoading && isStale(question, cart.cart)
  // While the server decides, the review that was just approved stays visible.
  const [asked, approval] = running ? messages.slice(-3) : []
  const approvedId = approval?.role === 'user' && approval.text === 'Yes' ? asked.id : null

  useEffect(() => {
    markOutdated.current = chat.markOutdated
  })

  const runningId = running?.id
  const items = countItems(cart.cart)
  const hasCartBar = items > 0

  useEffect(() => {
    if (runningId) isAtEnd.current = true // The user has just sent something.
  }, [runningId])

  useEffect(() => {
    // After the browser has moved the focus to a new question.
    const frame = requestAnimationFrame(() => {
      const element = scroll.current
      if (!element) return
      // The welcome is read from its start. A problem is shown below it.
      if (messages.length === 0 && !problem) element.scrollTop = 0
      else if (isAtEnd.current) element.scrollTop = element.scrollHeight
    })
    return () => cancelAnimationFrame(frame)
    // The cart bar takes space from the messages.
  }, [messages, running, problem, hasCartBar])

  useEffect(() => {
    // Turning a phone must not move the last question out of sight.
    const stay = () => {
      const element = scroll.current
      if (element && isAtEnd.current) element.scrollTop = element.scrollHeight
    }
    window.addEventListener('resize', stay)
    return () => window.removeEventListener('resize', stay)
  }, [])

  const wait = useCountdown(problem?.kind === 'rate_limited' ? problem.until : null)
  const isBusy = running !== null || chat.isLoading
  const isBlocked =
    isBusy ||
    wait > 0 ||
    ['conversation_full', 'disconnected', 'unreachable'].includes(problem?.kind ?? '')
  const isWelcome = !chat.isLoading && messages.length === 0 && problem?.kind !== 'unreachable'

  function sendMessage(message: string) {
    chat.send({ message })
  }

  function sendAnswer(answer: 'Yes' | 'No') {
    chat.send({ answer })
  }

  function closeCart() {
    flushSync(() => setIsCartOpen(false))
    // The button that opened the cart is gone when the cart is empty.
    if (document.activeElement === document.body) document.getElementById('main')?.focus()
  }

  function review() {
    setIsCartOpen(false)
    chat.send({ action: 'review_order' })
  }

  const panel = {
    control: cart,
    isGenieWorking: isBusy,
    isChatBlocked: isBlocked,
    onReview: review,
  }

  return (
    <div className="chat-page">
      <title>Chat · Twiggy Genie</title>
      <section className={`chat ${isWelcome ? 'chat-welcome' : ''}`} aria-label="Chat with Genie">
        <div
          className="chat-scroll"
          ref={scroll}
          // While Genie works, nothing inside takes the focus, but the arrow keys must scroll.
          role="group"
          aria-label="Messages"
          tabIndex={messages.length > 0 ? 0 : undefined}
          onScroll={({ currentTarget: element }) => {
            const rest = element.scrollHeight - element.clientHeight - element.scrollTop
            // New steps can arrive before this event, so only moving up means leaving the end. The
            // browser also moves up when content shrinks, such as a review that was answered.
            const isResized = element.scrollHeight !== lastHeight.current
            if (rest < NEAR_END_PX) isAtEnd.current = true
            else if (element.scrollTop < lastTop.current && !isResized) isAtEnd.current = false
            lastTop.current = element.scrollTop
            lastHeight.current = element.scrollHeight
          }}
        >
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
          {isWelcome && <Welcome isDisabled={isBlocked} onSend={sendMessage} />}
          <div role="log" aria-label="Conversation" className="messages">
            {messages.map((message, index) => {
              if (message.role === 'user') {
                return (
                  <article key={message.id} className="message message-user">
                    <h2 className="visually-hidden">You</h2>
                    <p className="message-text">{message.text}</p>
                  </article>
                )
              }
              return (
                <AssistantMessage
                  key={message.id}
                  message={message}
                  running={running?.id === message.id ? running : null}
                >
                  {/* A question already shows the cart that it is about. */}
                  {message.results && !message.question && (
                    <AnswerResults
                      results={message.results}
                      cart={cart}
                      isLatest={message === messages.at(-1)}
                      isLocked={isBusy}
                      onOpenCart={() => setIsCartOpen(true)}
                    />
                  )}
                  {message.question?.action === 'order' && (
                    <OrderQuestion
                      question={message.question}
                      isOpen={message.question === question}
                      isSending={message.id === approvedId}
                      // The user's answer comes between a question and what followed.
                      isAccepted={hasAccepted(messages[index + 2])}
                      isOutdated={chat.isOutdated || isCartStale || isElsewhere}
                      isDisabled={isBlocked || cart.isBusy}
                      onAnswer={sendAnswer}
                      onReview={review}
                    />
                  )}
                  {message.question?.action === 'cancellation' && (
                    <QuestionCard
                      question={message.question}
                      isOpen={message.question === question}
                      isDisabled={isBlocked || cart.isBusy}
                      onAnswer={sendAnswer}
                    />
                  )}
                  {message.results?.order && <OrderPlaced order={message.results.order} />}
                  {isRefused(message) && message === messages.at(-1) && (
                    <div className="review-next">
                      <button
                        type="button"
                        className="button"
                        disabled={isBlocked || cart.isBusy}
                        onClick={review}
                      >
                        Review again
                      </button>
                    </div>
                  )}
                </AssistantMessage>
              )
            })}
          </div>
          {problem && (
            <ChatProblem
              problem={problem}
              chat={chat}
              hasItems={hasCartBar}
              isBlocked={isBlocked || cart.isBusy}
              onReview={review}
            />
          )}
        </div>
        <div className="chat-foot">
          {hasCartBar && (
            <button type="button" className="cart-bar" onClick={() => setIsCartOpen(true)}>
              {cart.cart!.problems.length > 0 && <Icon name="alert" />}
              <span>{count(items, 'item')}</span>
              <span className="amount">{rupees(cart.cart!.total)}</span>
              {cart.cart!.problems.length > 0 && (
                <span className="visually-hidden">Needs your attention.</span>
              )}
              <span className="cart-bar-open">View cart</span>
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
        <CartPanel {...panel} />
      </aside>
      {isCartOpen && (
        <Dialog title="Your cart" className="cart-sheet" onClose={closeCart}>
          <CartPanel {...panel} onClose={closeCart} />
        </Dialog>
      )}
    </div>
  )
}
