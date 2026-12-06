import { useState, type FormEvent } from 'react'
import { account, setAccount, useAccount, type Account, type AddressInput, type SavedAddress } from '../../api/account'
import { cartApi } from '../../api/cart'
import { api } from '../../api/client'
import type { Checkout } from '../../api/orders'
import { goTo } from '../../navigate'
import { pay } from '../../razorpay'
import { errorMessage, fieldErrors } from '../../api/client'
import { formatPrice } from '../../format'
import Link from '../../Link'
import { useApi } from '../../useApi'
import { STATES, cleanPhone } from '../Checkout/validate'
import SignIn from './SignIn'

const STATUS: Record<string, string> = {
  new: 'Placed', confirmed: 'Confirmed', in_production: 'Being made', ready: 'Ready to ship', shipped: 'Shipped',
  delivered: 'Delivered', cancelled: 'Cancelled', returned: 'Returned',
}

function Problem({ error }: { error: unknown }) {
  return error ? <p className="problem" role="alert">{errorMessage(error)}</p> : null
}

function Profile({ me }: { me: Account }) {
  const [name, setName] = useState(me.name)
  const [phone, setPhone] = useState(me.phone)
  const [error, setError] = useState<unknown>(null)
  const [saved, setSaved] = useState(false)
  async function save(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSaved(false)
    try {
      setAccount((await account.update({ name: name.trim(), phone: phone.trim() })).account)
      setSaved(true)
    } catch (err) {
      setError(err)
    }
  }
  return (
    <form className="account-card" aria-label="Your details" noValidate onSubmit={(e) => void save(e)}>
      <h2>Your details</h2>
      <p className="muted">Signed in as <strong>{me.email}</strong></p>
      <div className="field">
        <label htmlFor="account-name">Name</label>
        <input id="account-name" autoComplete="name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="account-phone">Mobile number</label>
        <input id="account-phone" autoComplete="tel" inputMode="tel" maxLength={20} value={phone}
          onChange={(e) => setPhone(e.target.value)} />
        {fieldErrors(error, 'phone').map((m) => <p key={m} className="field-error">{m}</p>)}
      </div>
      <button type="submit" className="btn btn-secondary">Save details</button>
      {saved && <p role="status">Saved.</p>}
      {!fieldErrors(error, 'phone').length && <Problem error={error} />}
    </form>
  )
}

function Password({ me }: { me: Account }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [done, setDone] = useState(false)
  async function save(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setDone(false)
    try {
      setAccount((await account.setPassword({ current_password: current, new_password: next })).account)
      setCurrent('')
      setNext('')
      setDone(true)
    } catch (err) {
      setError(err)
    }
  }
  const fieldError = [...fieldErrors(error, 'current_password'), ...fieldErrors(error, 'new_password')]
  return (
    <form className="account-card" aria-label="Password" noValidate onSubmit={(e) => void save(e)}>
      <h2>Password</h2>
      <p className="muted">
        {me.has_password ? 'Change your password. Forgot it? Sign out and sign in with an emailed code, then set a new one here.'
          : 'Set a password to sign in without waiting for an emailed code.'}
      </p>
      {me.has_password && (
        <div className="field">
          <label htmlFor="account-current">Current password</label>
          <input id="account-current" type="password" autoComplete="current-password" value={current}
            onChange={(e) => setCurrent(e.target.value)} />
        </div>
      )}
      <div className="field">
        <label htmlFor="account-new">New password</label>
        <input id="account-new" type="password" autoComplete="new-password" value={next}
          onChange={(e) => setNext(e.target.value)} />
        <p className="muted">At least 10 characters, not only numbers.</p>
      </div>
      <button type="submit" className="btn btn-secondary" disabled={!next}>
        {me.has_password ? 'Change password' : 'Set password'}
      </button>
      {done && <p role="status">Password saved. Other devices are signed out.</p>}
      {fieldError.map((m) => <p key={m} className="field-error">{m}</p>)}
      {!fieldError.length && <Problem error={error} />}
    </form>
  )
}

const BLANK: AddressInput = { name: '', phone: '', address: { line1: '', line2: '', city: '', state: '', pin: '' } }

function AddressForm({ onSaved, onCancel }: { onSaved: () => void; onCancel: () => void }) {
  const [v, setV] = useState<AddressInput>(BLANK)
  const [error, setError] = useState<unknown>(null)
  const set = (k: keyof AddressInput['address'], value: string) => setV({ ...v, address: { ...v.address, [k]: value } })
  async function save(event: FormEvent) {
    event.preventDefault()
    setError(null)
    try {
      await account.addAddress({ ...v, phone: cleanPhone(v.phone) ?? v.phone })
      onSaved()
    } catch (err) {
      setError(err)
    }
  }
  const input = (id: string, label: string, value: string, onChange: (s: string) => void, extra = {}) => (
    <div className="field">
      <label htmlFor={`address-${id}`}>{label}</label>
      <input id={`address-${id}`} value={value} onChange={(e) => onChange(e.target.value)} {...extra} />
    </div>
  )
  return (
    <form aria-label="New address" noValidate onSubmit={(e) => void save(e)}>
      {input('name', 'Full name', v.name, (s) => setV({ ...v, name: s }), { autoComplete: 'name', maxLength: 120 })}
      {input('phone', 'Mobile number', v.phone, (s) => setV({ ...v, phone: s }), { autoComplete: 'tel', inputMode: 'tel' })}
      {input('line1', 'Address', v.address.line1, (s) => set('line1', s), { autoComplete: 'address-line1', maxLength: 200 })}
      {input('line2', 'Address line 2 (optional)', v.address.line2, (s) => set('line2', s), { maxLength: 200 })}
      {input('city', 'City or town', v.address.city, (s) => set('city', s), { maxLength: 80 })}
      <div className="field">
        <label htmlFor="address-state">State</label>
        <select id="address-state" value={v.address.state} onChange={(e) => set('state', e.target.value)}>
          <option value="">Choose…</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      {input('pin', 'PIN code', v.address.pin, (s) => set('pin', s), { inputMode: 'numeric', maxLength: 6 })}
      <button type="submit" className="btn btn-secondary">Save address</button>
      <button type="button" className="link-button" onClick={onCancel}>Cancel</button>
      <Problem error={error} />
    </form>
  )
}

function addressLine(a: SavedAddress): string {
  const x = a.address
  return [x.line1, x.line2, x.city, `${x.state} ${x.pin}`].filter(Boolean).join(', ')
}

function Addresses() {
  const list = useApi((signal) => account.addresses(signal))
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState<unknown>(null)
  async function change(step: () => Promise<unknown>) {
    setError(null)
    try {
      await step()
      list.reload()
    } catch (err) {
      setError(err)
    }
  }
  return (
    <section className="account-card" aria-label="Addresses">
      <h2>Addresses</h2>
      {list.loading && <p role="status">Loading…</p>}
      {list.data && list.data.length === 0 && <p className="muted">No saved address yet. One used at checkout is saved here.</p>}
      <ul className="plain-list">
        {(list.data ?? []).map((a) => (
          <li key={a.id}>
            <strong>{a.name}</strong> · {a.phone}{a.is_default && <span className="muted"> (default)</span>}
            <br />{addressLine(a)}
            <br />
            {!a.is_default && (
              <button type="button" className="link-button" onClick={() => void change(() => account.changeAddress(a.id, { is_default: true }))}>
                Make default<span className="visually-hidden"> {a.name}</span>
              </button>
            )}
            <button type="button" className="link-button" onClick={() => void change(() => account.removeAddress(a.id))}>
              Remove<span className="visually-hidden"> {a.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {adding ? <AddressForm onSaved={() => {
        setAdding(false)
        list.reload()
      }} onCancel={() => setAdding(false)} /> : (
        <button type="button" className="btn btn-secondary" onClick={() => setAdding(true)}>Add an address</button>
      )}
      <Problem error={error ?? list.error} />
    </section>
  )
}

/** Pay an unpaid online order again (the window was closed, the gateway was down at checkout; #339). */
function PayNow({ token }: { token: string }) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  async function go() {
    setBusy(true)
    setError(null)
    try {
      const checkout = await api.post<Checkout>(`/store/account/orders/${token}/pay/`)
      if (!checkout.key_id) {
        goTo(`/orders/${token}`)
        return
      }
      if ((await pay(checkout, `Order ${checkout.order_no}`)) === 'paid') goTo(`/orders/${token}`)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      {' '}<button type="button" className="link-button" disabled={busy} onClick={() => void go()}>Pay now</button>
      <Problem error={error} />
    </>
  )
}

function Orders() {
  const list = useApi((signal) => account.orders(signal))
  return (
    <section className="account-card" aria-label="Your orders">
      <h2>Your orders</h2>
      {list.loading && <p role="status">Loading…</p>}
      {list.data && list.data.length === 0 && <p className="muted">No orders yet.</p>}
      <ul className="plain-list">
        {(list.data ?? []).map((o) => (
          <li key={o.order_no}>
            <Link href={`/orders/${o.public_token}`}>{o.order_no}</Link>{' '}
            · {new Date(o.placed_at).toLocaleDateString('en-IN')} · {formatPrice(o.total)} · {STATUS[o.status] ?? o.status}
            {o.payment_status === 'pending' && o.status !== 'cancelled' && <span className="muted"> (awaiting payment)</span>}
            {o.payment_status === 'pending' && o.status === 'new' && o.payment_mode !== 'offline' && <PayNow token={o.public_token} />}
            <br />{o.items.map((i) => (i.qty > 1 ? `${i.name} × ${i.qty}` : i.name)).join(', ')}
            {o.shipments.map((s) => (
              <span key={s.awb}><br />Shipped by {s.carrier || 'courier'}, tracking number {s.awb}</span>
            ))}
          </li>
        ))}
      </ul>
      <Problem error={list.error} />
    </section>
  )
}

function Wishlist() {
  const list = useApi((signal) => cartApi.wishlist(signal))
  const [error, setError] = useState<unknown>(null)
  return (
    <section className="account-card" aria-label="Wishlist">
      <h2>Wishlist</h2>
      {list.data && list.data.length === 0 && <p className="muted">Nothing saved yet. “Save to wishlist” keeps a product or a design here.</p>}
      <ul className="plain-list">
        {(list.data ?? []).map((w) => (
          <li key={w.id}>
            <Link href={w.link}>{w.name}</Link>
            {w.price && <span> · {formatPrice(w.price)}</span>}
            {!w.on_sale && <span className="muted"> (not on sale right now)</span>}{' '}
            <button type="button" className="link-button" onClick={() => {
              setError(null)
              cartApi.unwish(w.id).then(list.reload).catch(setError)
            }}>Remove<span className="visually-hidden"> {w.name}</span></button>
          </li>
        ))}
      </ul>
      <Problem error={error ?? list.error} />
    </section>
  )
}

/** /account (#337): signed out, the sign-in; signed in, the customer's details, password, addresses and orders. */
export default function AccountPage() {
  const me = useAccount()
  const [error, setError] = useState<unknown>(null)
  if (me === undefined) return <p role="status">Loading…</p>
  if (me === null) {
    return (
      <div className="account-page">
        <h1>Your account</h1>
        <SignIn note="New here? Sign in with an emailed code and your account is made. You need one to order." />
      </div>
    )
  }
  async function signOut() {
    try {
      await account.logout()
      setAccount(null)
    } catch (err) {
      setError(err)
    }
  }
  return (
    <div className="account-page">
      <h1>Your account</h1>
      <Orders />
      <Wishlist />
      <Addresses />
      <Profile me={me} />
      <Password me={me} />
      <button type="button" className="btn btn-secondary" onClick={() => void signOut()}>Sign out</button>
      <Problem error={error} />
    </div>
  )
}
