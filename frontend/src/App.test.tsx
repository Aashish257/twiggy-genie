import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from './App'
import { signOut } from './session/session'

beforeEach(() => {
  signOut()
  vi.stubGlobal('fetch', vi.fn<typeof fetch>())
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test.each(['/', '/orders', '/profile', '/unknown'])('%s needs a login', (path) => {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )

  expect(screen.getByRole('button', { name: 'Log in' })).toBeTruthy()
  expect(fetch).not.toHaveBeenCalled()
})
