import { useEffect, useState } from 'react'
import { request } from '../api/client'
import type { Profile, Question } from '../api/types'

/**
 * Whether the profile has another address than the order preview, for example after a visit to
 * the profile. This only tells the user early: the server checks everything again.
 */
export function useAddressChange(question: Question | null): boolean {
  const [seen, setSeen] = useState<{ question: Question; address: string | null } | null>(null)
  const isOrder = question?.action === 'order'

  useEffect(() => {
    if (!question || !isOrder) return
    const controller = new AbortController()
    request<Profile>('/profile', { signal: controller.signal })
      .then((profile) => setSeen({ question, address: profile.delivery_address }))
      .catch(() => {}) // Then the server notices it.
    return () => controller.abort()
  }, [question, isOrder])

  return isOrder && seen?.question === question && seen.address !== question.address
}
