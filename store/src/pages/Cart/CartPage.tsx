import { useEffect, useState } from 'react'
import { useAccount } from '../../api/account'
import { cartApi, cartChanged, readLocal, removeLocal, whenMerged, type Cart } from '../../api/cart'
import { ApiError, errorMessage } from '../../api/client'
import { formatPrice } from '../../format'
import Link from '../../Link'
import SignIn from '../Account/SignIn'
import CheckoutForm from '../Checkout/CheckoutForm'

/** /cart (#339): the lines, priced and checked now, then one checkout for all of them. Signed out: what this browser
 * keeps, and a sign-in (the lines move into the account). */
export default function CartPage() {
  const me = useAccount()
  const [cart, setCart] = useState<Cart | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [local, setLocal] = useState(readLocal)

  const [round, setRound] = useState(0)
  useEffect(() => {
    if (!me) return
    const controller = new AbortController()
    whenMerged().then(() => cartApi.get(controller.signal)).then((c) => {
      setCart(c)
      cartChanged(c)
    }).catch((err: unknown) => {
      if (!(err instanceof DOMException && err.name === 'AbortError')) setError(err)
    })
    return () => controller.abort()
  }, [me, round])

  async function change(step: () => Promise<Cart>) {
    setError(null)
    try {
      const next = await step()
      setCart(next)
      cartChanged(next)
    } catch (err) {
      setError(err)
    }
  }

  if (me === undefined) return <p role="status">Loading…</p>
  if (me === null) {
    return (
      <section aria-label="Your cart" className="account-page">
        <h1>Your cart</h1>
        {local.length === 0 ? <p>Your cart is empty. Have a look at <Link href="/shop">the shop</Link>.</p> : (
          <ul className="plain-list" aria-label="In your cart">
            {local.map((l, i) => (
              <li key={i}>
                {'product' in l ? `${l.product} × ${l.qty}` : 'A made-to-order piece'}{' '}
                <button type="button" className="link-button" onClick={() => {
                  removeLocal(i)
                  setLocal(readLocal())
                }}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        <SignIn heading="Sign in to see prices and order" note="Your cart moves into your account when you sign in." />
      </section>
    )
  }
  if (!cart) return error ? <p className="problem" role="alert">{errorMessage(error)}</p> : <p role="status">Loading your cart…</p>
  return (
    <section aria-label="Your cart" className="account-page">
      <h1>Your cart</h1>
      {cart.lines.length === 0 ? (
        <p>Your cart is empty. Have a look at <Link href="/shop">the shop</Link>, or see your orders in{' '}
          <Link href="/account">your account</Link>.</p>
      ) : (
        <ul className="plain-list cart-lines" aria-label="In your cart">
          {cart.lines.map((l) => (
            <li key={l.id} className="cart-line">
              {l.image_url && <img src={l.image_url} alt="" />}
              <div>
                <strong>{l.kind === 'product' ? <Link href={l.link ?? `/shop/${encodeURIComponent(l.sku ?? '')}`}>{l.name}</Link> : l.name}</strong>
                {l.detail && <span className="muted"> · {l.detail}</span>}
                <br />
                {l.unit_price && formatPrice(l.unit_price)}
                {l.kind === 'product' && (
                  <label>
                    {' '}× <span className="visually-hidden">Quantity of {l.name}</span>
                    <select value={l.qty} onChange={(e) => void change(() => cartApi.setQty(l.id, Number(e.target.value)))}>
                      {Array.from({ length: 20 }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
                    </select>
                  </label>
                )}
                {l.price_changed && <p className="muted">The price changed from {formatPrice(l.price_changed)}.</p>}
                {l.problem && <p className="problem">{l.problem}</p>}
                <button type="button" className="link-button" onClick={() => void change(() => cartApi.remove(l.id))}>
                  Remove<span className="visually-hidden"> {l.name}</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {error !== null && <p className="problem" role="alert">{errorMessage(error)}</p>}
      {cart.lines.length > 0 && (
        <>
          <p className="estimate-price"><span className="estimate-label">Total</span> {formatPrice(cart.total)}</p>
          {cart.can_checkout ? (
            <CheckoutForm key={cart.total} quoteToken="cart" price={cart.total} sizeName="" productName="piece"
              design={cart.photo ? null : 'cart'} clearSession={() => undefined}
              placeOrder={async (body) => {
                try {
                  const placed = await cartApi.checkout({ ...body, total: cart.total })
                  cartChanged({ lines: [], total: '0', can_checkout: false })
                  return placed
                } catch (err) {
                  // a price or the stock changed meanwhile: show the cart as it is now
                  if (err instanceof ApiError && err.status === 409) setRound((n) => n + 1)
                  throw err
                }
              }} />
          ) : (
            <p className="muted">Remove or change the lines marked above to order.</p>
          )}
        </>
      )}
    </section>
  )
}
