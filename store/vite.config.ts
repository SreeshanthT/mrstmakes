/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174, // the admin panel uses 5173
    // the Django dev server; same origin for the browser, so no CORS is needed in development.
    // /media serves the local storage links (photo uploads without S3)
    proxy: { '/api': 'http://127.0.0.1:8000', '/media': 'http://127.0.0.1:8000' },
    // brand tokens are read from ../branding (one source of truth); nothing else outside store/ is served
    fs: { allow: ['.', '../branding'] },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
