/** The quote being followed, kept for this browser tab so a reload resumes it (docs/06 quotes). */
const KEY = 'msm.store.quote'

export const POLL_MS = 3000 // how often a quote being sliced is checked

export interface SavedQuote {
  token: string
  sizeId: number
}

export function readSavedQuote(): SavedQuote | null {
  try {
    const raw = window.sessionStorage.getItem(KEY)
    const value = raw ? (JSON.parse(raw) as Partial<SavedQuote>) : null
    return value && typeof value.token === 'string' && typeof value.sizeId === 'number'
      ? { token: value.token, sizeId: value.sizeId }
      : null
  } catch {
    return null // storage blocked or garbled: start fresh
  }
}

export function saveQuote(quote: SavedQuote | null): void {
  try {
    if (quote) window.sessionStorage.setItem(KEY, JSON.stringify(quote))
    else window.sessionStorage.removeItem(KEY)
  } catch {
    // private mode or blocked storage: the quote still works, it just will not survive a reload
  }
}
