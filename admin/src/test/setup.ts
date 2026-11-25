import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { setUnauthorizedHandler } from '../api/client'
import { writeToken } from '../auth/storage'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.localStorage.clear()
  writeToken(null)
  setUnauthorizedHandler(null)
})
