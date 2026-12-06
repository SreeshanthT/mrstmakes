import { useState } from 'react'
import { api, fieldErrors, formErrorMessage, type Page } from '../../api/client'
import type { Address, Customer } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'

const CUSTOMER_FIELDS = ['name', 'phone', 'email', 'address_json']
const ADDRESS: { key: keyof Address; label: string }[] = [
  { key: 'line1', label: 'Address line 1' },
  { key: 'line2', label: 'Address line 2' },
  { key: 'city', label: 'City' },
  { key: 'state', label: 'State' },
  { key: 'pincode', label: 'PIN code' },
]

/** Add a customer and hand it back (POST /customers/). */
function NewCustomer({
  channel,
  onCreated,
  onClose,
}: {
  channel: number | null
  onCreated: (c: Customer) => void
  onClose: () => void
}) {
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [email, setEmail] = useState('')
  const [address, setAddress] = useState<Address>({})
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    setError(null)
    // only the lines filled in are kept
    const address_json = Object.fromEntries(
      Object.entries(address)
        .map(([k, v]) => [k, (v ?? '').trim()])
        .filter(([, v]) => v),
    )
    try {
      onCreated(
        await api.post<Customer>('/customers/', {
          name: name.trim(), phone: phone.trim(), email: email.trim(), address_json,
          // where we first saw them (docs/05)
          ...(channel ? { source_channel: channel } : {}),
        }),
      )
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <div className="subform" role="group" aria-label="New customer">
      <ErrorBanner message={formErrorMessage(error, CUSTOMER_FIELDS)} />
      <div className="form-grid">
        <Field label="Name" errors={fieldErrors(error, 'name')}>
          <input value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Phone" errors={fieldErrors(error, 'phone')}>
          <input type="tel" value={phone} maxLength={30} onChange={(e) => setPhone(e.target.value)} />
        </Field>
        <Field label="Email" errors={fieldErrors(error, 'email')}>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        {ADDRESS.map((a) => (
          <Field key={a.key} label={a.label} errors={a.key === 'line1' ? fieldErrors(error, 'address_json') : []}>
            <input value={address[a.key] ?? ''} onChange={(e) => setAddress({ ...address, [a.key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <div className="form-actions">
        <Button onClick={() => void save()} busy={busy} disabled={!name.trim()}>
          Add customer
        </Button>
        <Button variant="secondary" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  )
}

/** Find an existing customer by name, phone or email, or add a new one. */
export function CustomerPicker({
  value,
  channel,
  onChange,
  errors,
}: {
  value: Customer | null
  /** the order's channel, kept on a customer added here */
  channel: number | null
  onChange: (c: Customer | null) => void
  errors: string[]
}) {
  const canAdd = can(useUser(), PERM.addCustomer)
  const [typed, setTyped] = useState('')
  const [search, setSearch] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const found = useApiData(
    (signal) =>
      search === null
        ? Promise.resolve(null)
        : api.get<Page<Customer>>('/customers/', { query: { search }, signal }),
    [search],
  )

  if (value) {
    return (
      <fieldset className="customer-picker">
        <legend>Customer</legend>
        <p>
          <strong>{value.name}</strong>
          {value.phone && ` · ${value.phone}`}
          {value.email && ` · ${value.email}`}{' '}
          <button type="button" className="link-button" onClick={() => onChange(null)}>
            Change customer
          </button>
        </p>
      </fieldset>
    )
  }

  const matches = (found.data?.results ?? []).filter((c) => c.active)
  const more = !!found.data?.next
  return (
    <fieldset className={errors.length ? 'customer-picker field-invalid' : 'customer-picker'}>
      <legend>Customer</legend>
      {adding ? (
        <NewCustomer
          channel={channel}
          onCreated={(c) => {
            setAdding(false)
            onChange(c)
          }}
          onClose={() => setAdding(false)}
        />
      ) : (
        <>
          <div className="action-row">
            <label className="visually-hidden" htmlFor="customer-search">
              Find a customer
            </label>
            <input
              id="customer-search"
              type="search"
              placeholder="Name, phone or email"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  setSearch(typed.trim())
                }
              }}
            />
            <Button variant="secondary" onClick={() => setSearch(typed.trim())} disabled={!typed.trim()}>
              Find
            </Button>
            {canAdd && (
              <Button variant="secondary" onClick={() => setAdding(true)}>
                New customer
              </Button>
            )}
          </div>
          <ErrorBanner message={found.error ? formErrorMessage(found.error) : null} onRetry={found.reload} />
          {search !== null && !found.loading && !found.error && (
            matches.length === 0 ? (
              <p className="muted">No customer matches “{search}”.</p>
            ) : (
              <ul className="plain-list" aria-label="Matching customers">
                {matches.map((c) => (
                  <li key={c.id}>
                    <button type="button" className="link-button" onClick={() => onChange(c)}>
                      {c.name}
                    </button>
                    {c.phone && <span className="muted"> · {c.phone}</span>}
                    {c.email && <span className="muted"> · {c.email}</span>}
                    {c.has_account && <span className="muted"> · Store account</span>}
                  </li>
                ))}
              </ul>
            )
          )}
          {more && !found.loading && <p className="muted">More customers match. Add the phone number to narrow the search.</p>}
        </>
      )}
      {errors.length > 0 && (
        <div className="field-error" aria-live="polite">
          {errors.join(' ')}
        </div>
      )}
    </fieldset>
  )
}
