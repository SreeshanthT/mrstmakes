/** The login token in localStorage. Storage can be blocked (private mode, policy), so every access is guarded. */
const KEY = 'mstmakes.admin.token'

// used when localStorage cannot be written: the session then lasts until the tab closes
let memoryToken: string | null = null
let useMemory = false

export function readToken(): string | null {
  if (useMemory) return memoryToken
  try {
    return window.localStorage.getItem(KEY)
  } catch {
    useMemory = true
    return memoryToken
  }
}

export function writeToken(token: string | null): void {
  memoryToken = token
  try {
    if (token) window.localStorage.setItem(KEY, token)
    else window.localStorage.removeItem(KEY)
    useMemory = false
  } catch {
    useMemory = true // blocked or full: keep the session in memory
  }
}
