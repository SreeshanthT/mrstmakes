import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'
import { setAccount } from '../api/account'

// jsdom has no canvas: answer null (no WebGL, no 2D) quietly instead of logging "not implemented"
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

// a signed-in customer unless a test says otherwise (ordering needs one, #337): no account request is made
beforeEach(() => setAccount({ email: 'anu@example.com', name: '', phone: '', has_password: false }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// jsdom has no scrolling; page changes call it
window.scrollTo = () => {}
