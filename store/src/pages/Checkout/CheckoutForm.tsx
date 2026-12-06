import { useEffect, useRef, useState } from 'react'
import { account, setAccount, useAccount, type SavedAddress } from '../../api/account'
import { ApiError, errorMessage } from '../../api/client'
import { orders, type Checkout, type NewOrder } from '../../api/orders'
import { payment, type PaymentMode } from '../../api/payment'
import { formatPrice } from '../../format'
import { goTo } from '../../navigate'
import { pay } from '../../razorpay'
import { turnstileToken } from '../../turnstile'
import { saveQuote } from '../Create/quoteSession'
import SignIn from '../Account/SignIn'
import AddToCart from '../Cart/AddToCart'
import { readPlaced, savePlaced } from './checkoutSession'
import { type CheckoutErrors, type CheckoutValues, EMPTY, STATES, cleanPhone, validate } from './validate'

/** Codes after which this quote cannot be ordered any more: the customer starts again. */
// design_unavailable: a ready-made design went off sale meanwhile; the customer picks again
const DEAD_QUOTE = new Set(['order_cancelled', 'quote_expired', 'quote_not_ready', 'design_unavailable'])
const FIELD_ORDER: (keyof CheckoutValues)[] = ['name', 'phone', 'line1', 'line2', 'city', 'state', 'pin', 'consent']

const whatsapp = (): string => (import.meta.env.VITE_WHATSAPP_NUMBER as string | undefined) ?? ''

type Step = 'idle' | 'checking' | 'ordering' | 'paying'

const STEP_TEXT: Record<Step, string> = {
  idle: '',
  checking: 'Checking you are not a robot…',
  ordering: 'Placing your order…',
  paying: 'Waiting for the payment window…',
}

/** The server's field errors, by form field ("address" ones are nested; "pin" stays "pin"). */
function serverErrors(err: ApiError): CheckoutErrors {
  const out: CheckoutErrors = {}
  const first = (value: unknown): string | undefined =>
    Array.isArray(value) ? String(value[0]) : typeof value === 'string' ? value : undefined
  const fields = err.fields as Record<string, unknown>
  for (const key of ['name', 'phone'] as const) {
    const message = first(fields[key])
    if (message) out[key] = message
  }
  const consent = first(fields.photo_consent)
  if (consent) out.consent = consent
  const address = fields.address
  if (address && typeof address === 'object' && !Array.isArray(address)) {
    for (const key of ['line1', 'line2', 'city', 'state', 'pin'] as const) {
      const message = first((address as Record<string, unknown>)[key])
      if (message) out[key] = message
    }
  }
  return out
}

/** A saved address as the form's values. */
function fromSaved(a: SavedAddress, consent: boolean): CheckoutValues {
  return { name: a.name, phone: a.phone, line1: a.address.line1, line2: a.address.line2, city: a.address.city,
    state: a.address.state, pin: a.address.pin, consent }
}

/**
 * Checkout for a quote whose final price is confirmed, for a signed-in customer (#337; signed out, it asks them to
 * sign in first): where to send it (a saved address or a new one, saved for next time), consent, the anti-bot check, the order, then
 * Razorpay's payment window. Paying goes to the order's status page, which waits for Razorpay's word to the
 * shop. Closing the window keeps the order: Pay now opens it again.
 */
export default function CheckoutForm({ quoteToken, price, sizeName, onStartAgain, design = null,
  productName = 'Lithophane', clearSession = () => saveQuote(null), placeOrder, onPlaced }: {
  quoteToken: string
  price: string
  sizeName: string
  /** what the payment window, the consent and the WhatsApp text call it: a lithophane or a honeycomb piece */
  productName?: string
  /** forget the quote being followed in this tab, once it is ordered (each product keeps its own) */
  clearSession?: () => void
  onStartAgain?: () => void
  /** a ready-made design: there is no photo of theirs, so the consent is to the terms only */
  design?: string | null
  /** how the order is placed (default: this one quote); the cart places every line at once (#339) */
  placeOrder?: (body: Omit<NewOrder, 'quote'>) => Promise<Checkout>
  /** told once the order is placed (or was, before a reload): the page stops offering add-ons (#340) */
  onPlaced?: () => void
}) {
  // an order placed in this tab before a reload: offer to pay it, never ask for the details again
  // (a cart's order is not kept in the tab: an unpaid one is paid from the account, #339)
  const [saved] = useState(() => (placeOrder ? null : readPlaced(quoteToken)))
  const [values, setValues] = useState<CheckoutValues>(saved?.values ?? EMPTY)
  const [errors, setErrors] = useState<CheckoutErrors>({})
  const [step, setStep] = useState<Step>('idle')
  const [problem, setProblem] = useState<string | null>(saved ? 'Your order is saved; pay when you are ready.' : null)
  const [contactUs, setContactUs] = useState(false)
  const [deadQuote, setDeadQuote] = useState(false)
  const [placed, setPlaced] = useState<Checkout | null>(saved?.checkout ?? null)
  useEffect(() => {
    if (placed) onPlaced?.()
  }, [placed, onPlaced])
  const [unpaid, setUnpaid] = useState(Boolean(saved))
  // until the shop's answer arrives (or if it fails) the button reads as before; the order's answer decides
  const [mode, setMode] = useState<PaymentMode>('razorpay')
  const box = useRef<HTMLDivElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const [focusFirstError, setFocusFirstError] = useState(0)
  const me = useAccount()
  const [savedAddresses, setSavedAddresses] = useState<SavedAddress[]>([])
  const [chosen, setChosen] = useState('')

  useEffect(() => {
    if (!me) return
    const controller = new AbortController()
    account.addresses(controller.signal).then((list) => {
      setSavedAddresses(list)
      const first = list.find((a) => a.is_default) ?? list[0]
      // the default address fills an untouched form
      if (first) {
        setValues((v) => (v.name || v.line1 ? v : fromSaved(first, v.consent)))
        setChosen((c) => c || String(first.id))
      }
    }).catch(() => undefined)
    return () => controller.abort()
  }, [me])

  useEffect(() => {
    const controller = new AbortController()
    payment.options(controller.signal).then((o) => setMode(o.mode)).catch(() => undefined)
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!focusFirstError) return
    const first = FIELD_ORDER.find((f) => errors[f])
    if (first) form.current?.querySelector<HTMLElement>(`#checkout-${first}`)?.focus()
  }, [focusFirstError, errors])

  const set = (field: keyof CheckoutValues) => (value: string | boolean) => {
    setValues((v) => ({ ...v, [field]: value }))
    setErrors((e) => ({ ...e, [field]: undefined }))
  }

  async function openPayment(checkout: Checkout) {
    if (checkout.payment_mode === 'offline') {
      // paid outside the app: the order page says how
      clearSession()
      savePlaced(null)
      goTo(`/orders/${checkout.public_token}`)
      return
    }
    if (!checkout.key_id) {
      if (import.meta.env.DEV) {
        // the development gateway takes no money: there is no window to open
        clearSession()
        goTo(`/orders/${checkout.public_token}`)
        return
      }
      throw new Error('Online payment is not set up yet. Please contact us to order.')
    }
    setStep('paying')
    const outcome = await pay(checkout, `${productName} ${sizeName}`)
    if (outcome === 'paid') {
      clearSession()
      savePlaced(null)
      goTo(`/orders/${checkout.public_token}`)
      return
    }
    setUnpaid(true)
    setProblem(outcome === 'failed'
      ? 'The payment did not go through. Nothing was charged; you can try again.'
      : 'Payment not completed. Your order is saved; pay when you are ready.')
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setProblem(null)
    setContactUs(false)
    setDeadQuote(false)
    const found = validate(values)
    setErrors(found)
    if (Object.keys(found).length > 0) {
      setProblem('Please check the highlighted details.')
      setFocusFirstError((n) => n + 1)
      return
    }
    try {
      setStep('checking')
      const turnstile = await turnstileToken(box.current)
      setStep('ordering')
      const body = {
        name: values.name.trim(),
        phone: cleanPhone(values.phone) ?? values.phone,
        address: { line1: values.line1.trim(), line2: values.line2.trim(), city: values.city.trim(),
          state: values.state, pin: values.pin.trim() },
        photo_consent: true as const,
        turnstile_token: turnstile,
      }
      const checkout = placeOrder ? await placeOrder(body) : await orders.create({ quote: quoteToken, ...body })
      setPlaced(checkout)
      if (!placeOrder) savePlaced({ quoteToken, checkout, values })
      await openPayment(checkout)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'already_paid') {
        const token = (err.fields as { public_token?: string }).public_token
        if (token) {
          clearSession()
          savePlaced(null)
          goTo(`/orders/${token}`)
          return
        }
      }
      if (err instanceof ApiError && err.code === 'sign_in_required') {
        setAccount(null) // signed out meanwhile (another tab, an expired session): sign in again
        return
      }
      if (err instanceof ApiError && err.code === 'order_exists') setContactUs(true)
      if (err instanceof ApiError && DEAD_QUOTE.has(err.code)) setDeadQuote(true)
      if (err instanceof ApiError && err.status === 400) {
        setErrors(serverErrors(err))
        setFocusFirstError((n) => n + 1)
      }
      setProblem(err instanceof ApiError || !(err instanceof Error) ? errorMessage(err) : err.message)
    } finally {
      setStep('idle')
    }
  }

  async function payAgain() {
    if (!placed) return
    setProblem(null)
    try {
      // paid meanwhile (a UPI request approved after the window closed), or cancelled: never open it again
      setStep('checking')
      const now = await orders.get(placed.public_token)
      if (now.payment_status !== 'pending') {
        clearSession()
        savePlaced(null)
        goTo(`/orders/${placed.public_token}`)
        return
      }
      if (now.status === 'cancelled') {
        savePlaced(null)
        setDeadQuote(true)
        setProblem('This order was cancelled because it was not paid in time. Please start a new quote.')
        return
      }
      await openPayment(placed)
    } catch (err) {
      setProblem(err instanceof Error ? err.message : errorMessage(err))
    } finally {
      setStep('idle')
    }
  }

  const busy = step !== 'idle'
  const number = whatsapp()
  const field = (name: keyof CheckoutValues, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <div className="field">
      <label htmlFor={`checkout-${name}`}>{label}</label>
      <input
        id={`checkout-${name}`}
        value={values[name] as string}
        onChange={(e) => set(name)(e.target.value)}
        aria-invalid={errors[name] ? true : undefined}
        aria-describedby={errors[name] ? `checkout-${name}-error` : undefined}
        disabled={busy || unpaid}
        {...props}
      />
      {errors[name] && <p id={`checkout-${name}-error`} className="field-error">{errors[name]}</p>}
    </div>
  )

  const startAgain = deadQuote && onStartAgain && (
    <button type="button" className="btn btn-secondary" onClick={() => {
      savePlaced(null)
      onStartAgain()
    }}>
      Start a new quote
    </button>
  )

  if (unpaid && placed) {
    return (
      <section className="checkout" aria-label="Payment">
        <p>Order <strong>{placed.order_no}</strong>: {formatPrice(placed.total)}</p>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {deadQuote ? startAgain : (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void payAgain()}>
            Pay now
          </button>
        )}
        {busy && <p role="status">{STEP_TEXT[step]}</p>}
        <p className="muted">An unpaid order is cancelled after 24 hours.</p>
      </section>
    )
  }

  // a single quote can also go into the cart, to order it with other things (#339)
  const toCart = placeOrder ? null : (
    <AddToCart lines={[{ quote: quoteToken }]} label="Add to cart instead" secondary />
  )
  if (me === undefined) return <p role="status">Checking whether you are signed in…</p>
  if (me === null) {
    return (
      <>
        {toCart}
        <SignIn heading="Sign in to order" note="Sign in with your email to place the order and follow it in your account. New here? An emailed code makes your account." />
      </>
    )
  }

  return (
    <form ref={form} className="checkout" aria-label="Checkout" noValidate onSubmit={(e) => void submit(e)}>
      {toCart}
      <h3>Where should we send it?</h3>
      <p className="muted">Ordering as {me.email}. We send the order emails there.</p>
      {savedAddresses.length > 0 && (
        <div className="field saved-addresses">
          <label htmlFor="checkout-saved">Saved address</label>
          <select id="checkout-saved" value={chosen} disabled={busy} onChange={(e) => {
            setChosen(e.target.value)
            const pick = savedAddresses.find((a) => String(a.id) === e.target.value)
            setValues((v) => (pick ? fromSaved(pick, v.consent) : { ...EMPTY, consent: v.consent }))
            setErrors({})
          }}>
            {savedAddresses.map((a) => <option key={a.id} value={a.id}>{a.name}, {a.address.line1}, {a.address.city}</option>)}
            <option value="">A new address</option>
          </select>
        </div>
      )}
      {field('name', 'Full name', { autoComplete: 'name', maxLength: 120 })}
      {field('phone', 'Mobile number', { autoComplete: 'tel', inputMode: 'tel', maxLength: 20 })}
      {field('line1', 'Address', { autoComplete: 'address-line1', maxLength: 200 })}
      {field('line2', 'Address line 2 (optional)', { autoComplete: 'address-line2', maxLength: 200 })}
      {field('city', 'City or town', { autoComplete: 'address-level2', maxLength: 80 })}
      <div className="field">
        <label htmlFor="checkout-state">State</label>
        <select id="checkout-state" value={values.state} onChange={(e) => set('state')(e.target.value)}
          aria-invalid={errors.state ? true : undefined}
          aria-describedby={errors.state ? 'checkout-state-error' : undefined} disabled={busy}>
          <option value="">Choose…</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        {errors.state && <p id="checkout-state-error" className="field-error">{errors.state}</p>}
      </div>
      {field('pin', 'PIN code', { autoComplete: 'postal-code', inputMode: 'numeric', maxLength: 6 })}
      <label className="consent">
        <input id="checkout-consent" type="checkbox" checked={values.consent}
          onChange={(e) => set('consent')(e.target.checked)} aria-invalid={errors.consent ? true : undefined}
          aria-describedby={errors.consent ? 'checkout-consent-error' : undefined} disabled={busy} />
        {design ? (
          <span>
            I agree to the <a href="/privacy" target="_blank" rel="noopener">privacy note and terms</a> for this
            order.
          </span>
        ) : (
          <span>
            You may use my photo to make this {productName.toLowerCase()}. It is deleted after delivery and the return window
            (<a href="/privacy" target="_blank" rel="noopener">privacy note</a>).
          </span>
        )}
      </label>
      {errors.consent && (
        <p id="checkout-consent-error" className="field-error">
          {design ? 'Please agree to the terms to order.' : errors.consent}
        </p>
      )}
      <div ref={box} className="turnstile" />
      <button type="submit" className="btn btn-primary" disabled={busy}>
        {mode === 'offline' ? `Place order: ${formatPrice(price)}` : `Pay ${formatPrice(price)}`}
      </button>
      {busy && <p role="status">{STEP_TEXT[step]}</p>}
      {problem && <p className="problem" role="alert">{problem}</p>}
      {startAgain}
      {contactUs && number && (
        <a className="btn btn-secondary" href={`https://wa.me/${number}?text=${encodeURIComponent(`${productName} order, quote ${quoteToken}`)}`}>
          Message us on WhatsApp
        </a>
      )}
      <p className="muted">
        {mode === 'offline'
          ? 'Free shipping in India. You pay after placing the order: we message you on WhatsApp with the UPI or bank details.'
          : 'Free shipping in India. Payment by Razorpay: UPI, cards or net banking.'}
      </p>
    </form>
  )
}
