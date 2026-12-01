/**
 * Cloudflare Turnstile, the anti-bot check on creating a quote (docs/06). With no site key (development and
 * tests) the backend's development token is used; the server accepts it only while it has no real secret.
 */
const SCRIPT = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
export const DEV_TOKEN = 'test-pass'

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
    tag.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error('Turnstile did not load')))
    tag.onerror = () => {
      loading = null
      reject(new Error('Turnstile did not load'))
    }
    document.head.appendChild(tag)
  })
  return loading
}

/** A fresh token: the widget shows in `box` (usually it passes without a click). */
export async function turnstileToken(box: HTMLElement | null): Promise<string> {
  const key = siteKey()
  if (!key) return DEV_TOKEN
  if (!box) throw new Error('No place for the anti-bot check.')
  const turnstile = await loadScript()
  return new Promise((resolve, reject) => {
    box.replaceChildren()
    const id = turnstile.render(box, {
      sitekey: key,
      callback: (token: string) => {
        resolve(token)
        setTimeout(() => turnstile.remove(id), 0)
      },
      'error-callback': () => reject(new Error('The anti-bot check failed. Please try again.')),
      'expired-callback': () => reject(new Error('The anti-bot check expired. Please try again.')),
    })
  })
}
