import { useRef, useState } from 'react'
import { account, setAccount } from '../../api/account'
import { ApiError, errorMessage, fieldErrors } from '../../api/client'
import { turnstileToken } from '../../turnstile'

type Way = 'code' | 'password'

/**
 * Sign in (#337): by a 6-digit code emailed to the customer (which also makes the account on the first sign-in, and
 * is how a forgotten password is reset), or by email and password.
 */
export default function SignIn({ heading = 'Sign in', note }: { heading?: string; note?: string }) {
  const [way, setWay] = useState<Way>('code')
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [sentTo, setSentTo] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const box = useRef<HTMLDivElement>(null)

  async function run(step: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await step()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const validEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())
  const sendCode = () => run(async () => {
    if (!validEmail) throw new ApiError(400, 'validation_error', 'Please enter a valid email address.')
    await account.sendCode(email.trim(), await turnstileToken(box.current))
    setSentTo(email.trim())
    setCode('')
  })
  const verify = () => run(async () => setAccount((await account.verify(sentTo ?? email.trim(), code.trim())).account))
  const login = () => run(async () => setAccount((await account.login(email.trim(), password)).account))

  const problem = error ? (fieldErrors(error, 'code')[0] ?? errorMessage(error)) : null
  return (
    <section className="sign-in" aria-label={heading}>
      <h2>{heading}</h2>
      {note && <p className="muted">{note}</p>}
      {sentTo ? (
        <form noValidate onSubmit={(e) => {
          e.preventDefault()
          void verify()
        }}>
          <p>We emailed a 6-digit code to <strong>{sentTo}</strong>. It works for 10 minutes.</p>
          <div className="field">
            <label htmlFor="sign-in-code">Code</label>
            <input id="sign-in-code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
              onChange={(e) => setCode(e.target.value)} disabled={busy} />
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy || code.trim().length !== 6}>Sign in</button>
          <button type="button" className="link-button" disabled={busy} onClick={() => setSentTo(null)}>
            Use another email
          </button>
        </form>
      ) : (
        <form noValidate onSubmit={(e) => {
          e.preventDefault()
          void (way === 'code' ? sendCode() : login())
        }}>
          <div className="field">
            <label htmlFor="sign-in-email">Email</label>
            <input id="sign-in-email" type="email" autoComplete="email" maxLength={254} value={email}
              onChange={(e) => setEmail(e.target.value)} disabled={busy} />
          </div>
          {way === 'password' && (
            <div className="field">
              <label htmlFor="sign-in-password">Password</label>
              <input id="sign-in-password" type="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} disabled={busy} />
            </div>
          )}
          <div ref={box} className="turnstile" />
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {way === 'code' ? 'Email me a code' : 'Sign in'}
          </button>
          <button type="button" className="link-button" disabled={busy} onClick={() => {
            setWay(way === 'code' ? 'password' : 'code')
            setError(null)
          }}>
            {way === 'code' ? 'Use my password instead' : 'Email me a code instead (or if you forgot your password)'}
          </button>
        </form>
      )}
      {busy && <p role="status">One moment…</p>}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </section>
  )
}
