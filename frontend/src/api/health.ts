const TIMEOUT_MS = 5000

/** Resolves if the backend is healthy and rejects otherwise. */
export async function checkHealth(signal: AbortSignal): Promise<void> {
  // An empty base URL means same origin, which the Vite server proxies to the backend.
  const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
  const response = await fetch(`${baseUrl}/api/health`, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
  })
  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`)
  }

  const body: unknown = await response.json()
  if (typeof body !== 'object' || body === null || !('status' in body) || body.status !== 'ok') {
    throw new Error('Unexpected health check response')
  }
}
