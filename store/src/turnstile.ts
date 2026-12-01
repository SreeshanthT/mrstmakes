/**
 * Cloudflare Turnstile, the anti-bot check on creating a quote (docs/06). In development (no site key) the
 * backend's development token is used; the server accepts it only while it has no real secret. A production
 * build without a site key fails clearly instead of sending that token.
 */
const SCRIPT = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
export const DEV_TOKEN = 'test-pass'
export const CHECK_TIMEOUT_MS = 60_000

interface TurnstileApi {
  render: (el: HTMLElement, options: Record<string, unknown>) => string
  remove: (id: string) => void
}

declare global {
  interface Window {
    turnstile?: TurnstileApi
  }
}

export const siteKey = (): string => (import.meta.env.VITE_TURNSTILE_SITEKEY as string | undefined) ?? ''

let loading: Promise<TurnstileApi> | null = null

function loadScript(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile)
  loading ??= new Promise((resolve, reject) => {
    const tag = document.createElement('script')
    tag.src = SCRIPT
    tag.async = true
    const fail = () => {
      loading = null // the next Continue may try again
      tag.remove()
      reject(new Error('The anti-bot check could not load. Please try again.'))
    }
    tag.onload = () => (window.turnstile ? resolve(window.turnstile) : fail())
    tag.onerror = fail
    document.head.appendChild(tag)
  })
  return loading
}

/** A fresh token: the widget shows in `box` (usually it passes without a click). */
export async function turnstileToken(box: HTMLElement | null): Promise<string> {
  const key = siteKey()
  if (!key) {
    if (import.meta.env.DEV) return DEV_TOKEN
    throw new Error('The shop is not set up to take quotes yet. Please try again later.')
  }
  if (!box) throw new Error('No place for the anti-bot check.')
  const turnstile = await loadScript()
  return new Promise((resolve, reject) => {
    box.replaceChildren()
    let id = ''
    const done = (finish: () => void) => {
      clearTimeout(timer)
      setTimeout(() => turnstile.remove(id), 0) // never leave a widget behind, whatever the outcome
      finish()
    }
    const failed = (message: string) => done(() => reject(new Error(message)))
    const timer = setTimeout(() => failed('The anti-bot check took too long. Please try again.'), CHECK_TIMEOUT_MS)
    id = turnstile.render(box, {
      sitekey: key,
      callback: (token: string) => done(() => resolve(token)),
      'error-callback': () => failed('The anti-bot check failed. Please try again.'),
      'expired-callback': () => failed('The anti-bot check expired. Please try again.'),
      'timeout-callback': () => failed('The anti-bot check took too long. Please try again.'),
    })
  })
}
