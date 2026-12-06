import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

// jsdom has no canvas: answer null (no WebGL, no 2D) quietly instead of logging "not implemented"
HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// jsdom has no scrolling; page changes call it
window.scrollTo = () => {}
