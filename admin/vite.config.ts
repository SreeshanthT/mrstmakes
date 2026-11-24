/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // the Django dev server; same origin for the browser, so no CORS is needed
    proxy: { '/api': 'http://127.0.0.1:8000' },
    // brand tokens are read from ../branding (one source of truth)
    fs: { allow: ['..'] },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
