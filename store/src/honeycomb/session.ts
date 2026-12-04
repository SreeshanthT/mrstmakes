/** The honeycomb quote being designed, kept for this browser tab: checkout (#249) continues from it. */
const KEY = 'msm.store.honeycomb'

export function savedHoneycombQuote(): string | null {
  try {
    return window.sessionStorage.getItem(KEY)
  } catch {
    return null
  }
}

export function rememberHoneycombQuote(token: string | null): void {
  try {
    if (token) window.sessionStorage.setItem(KEY, token)
    else window.sessionStorage.removeItem(KEY)
  } catch {
    // blocked storage: the page still works, a reload just starts over
  }
}
