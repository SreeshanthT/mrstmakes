/** The login token in localStorage. Storage can be blocked (private mode, policy), so every access is guarded. */
const KEY = 'mstmakes.admin.token'

// used when localStorage is unavailable: the session then lasts until the tab closes
let memoryToken: string | null = null

export function readToken(): string | null {
  try {
    return window.localStorage.getItem(KEY)
  } catch {
    return memoryToken
  }
}

export function writeToken(token: string | null): void {
  memoryToken = token
  try {
    if (token) window.localStorage.setItem(KEY, token)
    else window.localStorage.removeItem(KEY)
  } catch {
    // storage blocked: memoryToken keeps the session
  }
}
