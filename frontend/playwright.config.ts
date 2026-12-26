import { defineConfig, devices } from '@playwright/test'

// Not the usual ports, so that servers for development can keep running.
const BACKEND = 'http://localhost:8055'
const FRONTEND = 'http://localhost:5175'

export default defineConfig({
  testDir: 'e2e',
  // The tests share one backend, and small machines run only a few browsers well.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: { baseURL: FRONTEND, trace: 'retain-on-failure', locale: 'en-IN' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: [
    {
      command: '.venv/bin/python -m tests.e2e_server 8055',
      cwd: '../backend',
      url: `${BACKEND}/api/health`,
      // Lets it delete its temporary database.
      gracefulShutdown: { signal: 'SIGTERM', timeout: 10_000 },
    },
    {
      command: 'npx vite --port 5175',
      url: FRONTEND,
      env: { BACKEND_URL: BACKEND, VITE_API_BASE_URL: '' },
    },
  ],
})
