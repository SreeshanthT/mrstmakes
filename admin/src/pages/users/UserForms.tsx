import { useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { RoleRow, StaffUser } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'

const PROFILE = ['first_name', 'last_name', 'email'] as const

function RoleSelect({ roles, value, onChange, disabled, ...rest }: {
  roles: RoleRow[]
  value: string
  onChange: (v: string) => void
  disabled?: boolean
  // id and aria-* from <Field>
  id?: string
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}) {
  return (
    <select {...rest} value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} required>
      <option value="">Choose a role</option>
      {roles.map((r) => (
        <option key={r.id} value={r.name}>
          {r.name}
        </option>
      ))}
    </select>
  )
}

/** Add a staff login with a role and a first password. */
export function AddUserForm({ roles, onSaved, onCancel }: {
  roles: RoleRow[]
  onSaved: (u: StaffUser) => void
  onCancel: () => void
}) {
  const [values, setValues] = useState({ username: '', first_name: '', last_name: '', email: '', role: '', password: '', confirm: '' })
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof values) => (v: string) => setValues((s) => ({ ...s, [k]: v }))
  const errors = (k: string) => [
    ...(error instanceof ApiError ? fieldErrors(error, k) : []),
    ...(k === 'confirm' && error === 'mismatch' ? ['The two passwords do not match.'] : []),
  ]

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (values.password !== values.confirm) {
      setError('mismatch')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const { confirm: _confirm, ...body } = values
      void _confirm
      onSaved(await api.post<StaffUser>('/users/', { ...body, username: body.username.trim() }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="Add user">
      <form onSubmit={submit} noValidate aria-label="Add user">
        <ErrorBanner message={error && error !== 'mismatch' ? formErrorMessage(error, [...PROFILE, 'username', 'role', 'password']) : null} />
        <Field label="Username" errors={errors('username')} hint="Used to sign in. Letters, digits and @ . + - _">
          <input value={values.username} onChange={(e) => set('username')(e.target.value)} autoComplete="off" required />
        </Field>
        <Field label="First name" errors={errors('first_name')}>
          <input value={values.first_name} onChange={(e) => set('first_name')(e.target.value)} />
        </Field>
        <Field label="Last name" errors={errors('last_name')}>
          <input value={values.last_name} onChange={(e) => set('last_name')(e.target.value)} />
        </Field>
        <Field label="Email" errors={errors('email')}>
          <input type="email" value={values.email} onChange={(e) => set('email')(e.target.value)} />
        </Field>
        <Field label="Role" errors={errors('role')} hint="What this person can see and do.">
          <RoleSelect roles={roles} value={values.role} onChange={set('role')} />
        </Field>
        <Field label="Password" errors={errors('password')} hint="At least 10 characters, not only digits.">
          <input type="password" value={values.password} onChange={(e) => set('password')(e.target.value)} autoComplete="new-password" />
        </Field>
        <Field label="Password again" errors={errors('confirm')}>
          <input type="password" value={values.confirm} onChange={(e) => set('confirm')(e.target.value)} autoComplete="new-password" />
        </Field>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            Add user
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}

/** Change one person's details, role, password, or switch the login off and on. */
export function ManageUser({ user, roles, isSelf, canChange, onSaved, onClose }: {
  user: StaffUser
  roles: RoleRow[]
  isSelf: boolean
  canChange: boolean
  onSaved: (u: StaffUser, message: string) => void
  onClose: () => void
}) {
  const [profile, setProfile] = useState({
    first_name: user.first_name, last_name: user.last_name, email: user.email, role: user.role ?? '',
  })
  const [password, setPassword] = useState({ password: '', confirm: '' })
  const [confirmActive, setConfirmActive] = useState(false)
  const [error, setError] = useState<{ part: string; err: unknown } | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const errs = (part: string, k: string) =>
    error?.part === part && error.err instanceof ApiError ? fieldErrors(error.err, k) : []

  async function run(part: string, call: () => Promise<StaffUser>, message: string, after?: () => void) {
    setBusy(part)
    setError(null)
    try {
      const saved = await call()
      after?.()
      onSaved(saved, message)
    } catch (err) {
      setError({ part, err })
    } finally {
      setBusy(null)
    }
  }

  function saveProfile(event: FormEvent) {
    event.preventDefault()
    const body: Record<string, string> = {}
    for (const k of PROFILE) if (profile[k] !== user[k]) body[k] = profile[k].trim()
    if (!isSelf && !user.is_superuser && profile.role && profile.role !== user.role) body.role = profile.role
    if (!Object.keys(body).length) return
    void run('profile', () => api.patch<StaffUser>(`/users/${user.id}/`, body), `Saved ${user.username}.`)
  }

  function savePassword(event: FormEvent) {
    event.preventDefault()
    if (password.password !== password.confirm) {
      setError({ part: 'password', err: 'mismatch' })
      return
    }
    void run(
      'password',
      () => api.post<StaffUser>(`/users/${user.id}/set-password/`, { password: password.password }),
      `New password set for ${user.username}.${isSelf ? '' : ' They are signed out and use it next time.'}`,
      () => setPassword({ password: '', confirm: '' }),
    )
  }

  const bannerFor = (part: string, known: string[]) =>
    error?.part === part && error.err !== 'mismatch' ? formErrorMessage(error.err, known) : null
  const disabled = !canChange || busy !== null

  return (
    <Panel title={`Manage ${user.username}`}>
      <form onSubmit={saveProfile} noValidate aria-label="Details and role">
        <ErrorBanner message={bannerFor('profile', [...PROFILE, 'role'])} />
        <Field label="First name" errors={errs('profile', 'first_name')}>
          <input value={profile.first_name} onChange={(e) => setProfile({ ...profile, first_name: e.target.value })} disabled={disabled} />
        </Field>
        <Field label="Last name" errors={errs('profile', 'last_name')}>
          <input value={profile.last_name} onChange={(e) => setProfile({ ...profile, last_name: e.target.value })} disabled={disabled} />
        </Field>
        <Field label="Email" errors={errs('profile', 'email')}>
          <input type="email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} disabled={disabled} />
        </Field>
        <Field
          label="Role"
          errors={errs('profile', 'role')}
          hint={
            user.is_superuser
              ? 'A superuser has every permission. Superusers are changed in Django admin.'
              : isSelf
                ? 'You cannot change your own role.'
                : undefined
          }
        >
          <RoleSelect
            roles={roles}
            value={user.is_superuser ? 'Owner' : profile.role}
            onChange={(role) => setProfile({ ...profile, role })}
            disabled={disabled || isSelf || user.is_superuser}
          />
        </Field>
        {canChange && (
          <div className="form-actions">
            <Button type="submit" busy={busy === 'profile'} disabled={busy !== null}>
              Save details
            </Button>
          </div>
        )}
      </form>

      {canChange && (
        <form onSubmit={savePassword} noValidate aria-label="New password">
          <ErrorBanner message={bannerFor('password', ['password'])} />
          <Field label="New password" errors={errs('password', 'password')} hint="At least 10 characters, not only digits.">
            <input type="password" value={password.password} onChange={(e) => setPassword({ ...password, password: e.target.value })} autoComplete="new-password" />
          </Field>
          <Field
            label="New password again"
            errors={error?.part === 'password' && error.err === 'mismatch' ? ['The two passwords do not match.'] : []}
          >
            <input type="password" value={password.confirm} onChange={(e) => setPassword({ ...password, confirm: e.target.value })} autoComplete="new-password" />
          </Field>
          <div className="form-actions">
            <Button type="submit" busy={busy === 'password'} disabled={busy !== null || !password.password}>
              Set password
            </Button>
          </div>
        </form>
      )}

      {canChange && !isSelf && (
        <div className="danger-zone">
          <ErrorBanner message={bannerFor('active', [])} />
          {!confirmActive ? (
            <Button variant={user.is_active ? 'danger' : 'secondary'} onClick={() => setConfirmActive(true)}>
              {user.is_active ? 'Deactivate login' : 'Reactivate login'}
            </Button>
          ) : (
            <div className="confirm" role="group" aria-label="Confirm">
              <p>
                {user.is_active
                  ? `Deactivate ${user.username}? They are signed out at once and cannot sign in until reactivated.`
                  : `Reactivate ${user.username}? They can sign in again with their password.`}
              </p>
              <div className="form-actions">
                <Button
                  variant={user.is_active ? 'danger' : 'primary'}
                  busy={busy === 'active'}
                  onClick={() =>
                    void run(
                      'active',
                      () => api.post<StaffUser>(`/users/${user.id}/${user.is_active ? 'deactivate' : 'reactivate'}/`),
                      `${user.username} is ${user.is_active ? 'deactivated' : 'active again'}.`,
                    )
                  }
                >
                  {user.is_active ? 'Yes, deactivate' : 'Yes, reactivate'}
                </Button>
                <Button variant="secondary" onClick={() => setConfirmActive(false)} disabled={busy !== null}>
                  Keep as is
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
      <div className="form-actions">
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      </div>
    </Panel>
  )
}
