import { useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'
import { fieldErrors, formErrorMessage } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { Button } from '../ui/Button'
import { ErrorBanner } from '../ui/ErrorBanner'
import { Field } from '../ui/Field'
import { Loading } from '../ui/Loading'

export default function LoginPage() {
  const { state, login } = useAuth()
  const location = useLocation()
  const asked = (location.state as { from?: unknown } | null)?.from
  // only paths inside the panel; never /login itself
  const from = typeof asked === 'string' && asked.startsWith('/') && !asked.startsWith('/login') ? asked : '/'
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  // once signed in (here or by a saved token) this sends the user on; the form does not navigate itself
  if (state.status === 'signed-in') return <Navigate to={from} replace />
  if (state.status === 'checking') return <Loading label="Checking your session" />

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <form className="login-card" onSubmit={submit} noValidate>
        <div className="login-brand">
          <span className="wordmark">Mr. ST Makes</span>
          <span className="app-name">Ops admin</span>
        </div>
        <h1>Sign in</h1>
        <ErrorBanner message={formErrorMessage(error, ['username', 'password'])} />
        <Field label="Username" errors={fieldErrors(error, 'username')}>
          <input
            name="username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            autoFocus
          />
        </Field>
        <Field label="Password" errors={fieldErrors(error, 'password')}>
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </Field>
        <Button type="submit" busy={busy} disabled={!username.trim() || !password}>
          {busy ? 'Signing in' : 'Sign in'}
        </Button>
      </form>
    </div>
  )
}
