import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// The frontend and backend share the .env file at the repository root.
const envDir = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, 'BACKEND_')

  return {
    envDir,
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      // Also used by `vite preview`.
      proxy: {
        '/api': env.BACKEND_URL || 'http://localhost:8000',
      },
    },
    test: {
      environment: 'jsdom',
      include: ['src/**/*.test.{ts,tsx}'], // Playwright runs the ones in e2e.
    },
  }
})
