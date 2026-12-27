import { useLayoutEffect, useRef } from 'react'
import type { ReactNode } from 'react'

interface Props {
  title: string
  className?: string
  onClose: () => void
  children: ReactNode
}

/** The browser keeps the focus inside, and closes it with Escape. */
export default function Dialog({ title, className = '', onClose, children }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)

  // Not a normal effect: that one ends after the element is gone, and closing it could no longer
  // return the focus to where it was.
  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  return (
    <dialog
      ref={dialog}
      className={className}
      aria-label={title}
      onCancel={(event) => {
        // In React, this event also arrives from a dialog inside this one.
        if (event.target !== dialog.current) return
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (event.target === dialog.current) onClose() // The area outside of it.
      }}
    >
      <div className="dialog-body">{children}</div>
    </dialog>
  )
}
