import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ApiError, api, setUnauthorizedHandler } from '../api/client'
import { readToken, writeToken } from './storage'

export interface User {
  id: number
  username: string
  /** display only: "Owner" for a superuser, else the user's group */
  role: string | null
  /** "app_label.codename" Django permissions; screens and buttons follow these */
  permissions: string[]
  is_superuser?: boolean
}

type AuthState =
  | { status: 'checking' }
  | { status: 'anonymous' }
  | { status: 'signed-in'; user: User }
  /** The saved token could not be checked (network or server error); it is kept so a retry can succeed. */
  | { status: 'unreachable'; message: string }

interface AuthContextValue {
  state: AuthState
  retry: () => void
  login: (username: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(() => (readToken() ? { status: 'checking' } : { status: 'anonymous' }))

  const endSession = useCallback(() => {
    writeToken(null)
    setState({ status: 'anonymous' })
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(endSession)
    return () => setUnauthorizedHandler(null)
  }, [endSession])

  // a saved token is checked once on load; a stale one ends up on the login page
  useEffect(() => {
    if (state.status !== 'checking') return
    let active = true
    api
      .get<User>('/me/')
      .then((user) => active && setState({ status: 'signed-in', user }))
      .catch((err: unknown) => {
        if (!active) return
        // only a refused token ends the session; other failures keep it for a retry
        if (err instanceof ApiError && err.status === 401) endSession()
        else setState({ status: 'unreachable', message: err instanceof Error ? err.message : 'Cannot reach the server' })
      })
    return () => {
      active = false
    }
  }, [state.status, endSession])

  const login = useCallback(async (username: string, password: string) => {
    const { token } = await api.post<{ token: string }>(
      '/auth/login/',
      { username, password },
      { anonymous: true },
    )
    writeToken(token)
    try {
      const user = await api.get<User>('/me/')
      setState({ status: 'signed-in', user })
    } catch (err) {
      writeToken(null)
      throw err
    }
  }, [])

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout/')
    } catch {
      // the token is dropped here either way
    } finally {
      endSession()
    }
  }, [endSession])

  const retry = useCallback(() => setState(readToken() ? { status: 'checking' } : { status: 'anonymous' }), [])

  const value = useMemo(() => ({ state, retry, login, logout }), [state, retry, login, logout])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider')
  return value
}

/** The signed-in user; only for components rendered behind RequireAuth. */
// eslint-disable-next-line react-refresh/only-export-components
export function useUser(): User {
  const { state } = useAuth()
  if (state.status !== 'signed-in') throw new Error('useUser needs a signed-in user')
  return state.user
}
