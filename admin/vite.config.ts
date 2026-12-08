/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // the Django dev server; same origin for the browser, so no CORS is needed.
    // /media serves the local storage links (photo uploads and downloads without S3)
    proxy: { '/api': 'http://127.0.0.1:8000', '/media': 'http://127.0.0.1:8000' },
    // brand tokens are read from ../branding and the honeycomb engine from ../web-shared; nothing else outside admin/ is served
    fs: { allow: ['.', '../branding', '../web-shared'] },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
