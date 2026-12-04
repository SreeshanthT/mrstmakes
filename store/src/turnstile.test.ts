import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CHECK_TIMEOUT_MS, DEV_TOKEN, turnstileToken } from './turnstile'

interface Options {
  callback: (t: string) => void
  'error-callback': () => void
}

let options: Options | null
const remove = vi.fn()

beforeEach(() => {
  options = null
  remove.mockReset()
  window.turnstile = {
    render: (_el: HTMLElement, o: Record<string, unknown>) => {
      options = o as unknown as Options
      return 'w1'
    },
    remove,
  }
})

afterEach(() => {
  vi.unstubAllEnvs()
  vi.useRealTimers()
  delete window.turnstile
})

describe('anti-bot check', () => {
  it('in development without a site key, uses the development token', async () => {
    expect(await turnstileToken(null)).toBe(DEV_TOKEN)
  })

  it('a production build without a site key refuses instead of sending the development token', async () => {
    vi.stubEnv('DEV', false)
    await expect(turnstileToken(null)).rejects.toThrow('not set up')
  })

  it('with a site key: the widget gives the token and is removed', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITEKEY', 'key-1')
    const box = document.createElement('div')
    const pending = turnstileToken(box)
    await vi.waitFor(() => expect(options).not.toBeNull())
    options!.callback('real-token')
    expect(await pending).toBe('real-token')
    await vi.waitFor(() => expect(remove).toHaveBeenCalledWith('w1'))
  })

  it('an error rejects and still removes the widget', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITEKEY', 'key-1')
    const pending = turnstileToken(document.createElement('div'))
    await vi.waitFor(() => expect(options).not.toBeNull())
    options!['error-callback']()
    await expect(pending).rejects.toThrow('failed')
    await vi.waitFor(() => expect(remove).toHaveBeenCalled())
  })

  it('a check that never finishes times out', async () => {
    vi.useFakeTimers()
    vi.stubEnv('VITE_TURNSTILE_SITEKEY', 'key-1')
    const pending = turnstileToken(document.createElement('div'))
    const caught = pending.catch((e: Error) => e)
    await vi.advanceTimersByTimeAsync(CHECK_TIMEOUT_MS + 1)
    expect(((await caught) as Error).message).toContain('too long')
  })
})
