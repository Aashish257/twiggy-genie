import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from './App'

const fetchMock = vi.fn<typeof fetch>()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
  vi.stubEnv('VITE_API_BASE_URL', '')
})

afterEach(() => {
  cleanup()
  fetchMock.mockReset()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

test('shows a checking state while the request is pending', () => {
  fetchMock.mockReturnValue(new Promise(() => {}))
  render(<App />)

  expect(screen.getByRole('status').textContent).toBe('Backend: Checking…')
})

test('shows connected when the backend is healthy', async () => {
  fetchMock.mockResolvedValue(Response.json({ status: 'ok' }))
  render(<App />)

  await screen.findByText('Backend: Connected')
  expect(fetchMock.mock.calls[0][0]).toBe('/api/health')
})

test('uses the configured backend URL', async () => {
  vi.stubEnv('VITE_API_BASE_URL', 'http://api.test/')
  fetchMock.mockResolvedValue(Response.json({ status: 'ok' }))
  render(<App />)

  await screen.findByText('Backend: Connected')
  expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/health')
})

test.each([
  ['the network fails', () => Promise.reject(new TypeError('Failed to fetch'))],
  ['the backend returns an error', () => Promise.resolve(new Response(null, { status: 503 }))],
  ['the response is not a health response', () => Promise.resolve(Response.json({}))],
])('shows unavailable when %s', async (_case, respond) => {
  fetchMock.mockImplementation(respond)
  render(<App />)

  await screen.findByText('Backend: Unavailable')
})
