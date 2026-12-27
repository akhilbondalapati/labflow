import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The browser always calls its own origin. In development Vite forwards API calls, and in
// the container nginx does, so the API needs no CORS configuration.
const target = process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8001'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5174,
    strictPort: true,
    proxy: { '/api': target, '/health': target, '/ready': target },
  },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.{ts,tsx}'],
    setupFiles: './tests/setup.ts',
    restoreMocks: true,
    unstubGlobals: true,
  },
})
