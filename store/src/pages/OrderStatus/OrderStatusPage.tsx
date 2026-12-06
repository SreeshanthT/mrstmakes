import { useEffect, useState } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { orders, type OrderStatus } from '../../api/orders'
import { whatsappLink } from '../../api/payment'
import { formatPrice } from '../../format'

export const ORDER_POLL_MS = 3000
/** After this long still unpaid, stop asking: the email (or a reload) tells the rest. */
export const ORDER_POLL_LIMIT_MS = 10 * 60 * 1000

const STATUS_TEXT: Record<string, string> = {
  new: 'Paid. We will start on it shortly.',
  confirmed: 'Paid. It is in our queue.',
  in_production: 'Paid. We are making your lithophane.',
  ready: 'Made and checked. It ships soon.',
  shipped: 'On its way to you.',
  delivered: 'Delivered. Enjoy it!',
  returned: 'Returned.',
}

/**
 * The order page linked from the confirmation email and reached after paying. Right after payment Razorpay's
 * word may still be on its way to the shop, so it checks every few seconds while the order is unpaid.
 */
export default function OrderStatusPage({ token }: { token: string }) {
  const [order, setOrder] = useState<OrderStatus | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const [gaveUp, setGaveUp] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const started = Date.now()
    let timer: ReturnType<typeof setTimeout> | null = null
    const again = (ms: number) => {
      if (Date.now() - started >= ORDER_POLL_LIMIT_MS) setGaveUp(true)
      else timer = setTimeout(poll, ms)
    }
    const poll = async () => {
      try {
        const o = await orders.get(token, controller.signal)
        setOrder(o)
        setProblem(null)
        // an offline order is paid by hand, days later perhaps: nothing to wait for here
        if (o.payment_status === 'pending' && o.status !== 'cancelled' && o.payment_mode !== 'offline') {
          again(ORDER_POLL_MS)
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (err instanceof ApiError && err.status === 404) {
          setMissing(true)
          return
        }
        setProblem(errorMessage(err))
        again(ORDER_POLL_MS * 2) // a passing hiccup: keep following
      }
    }
    void poll()
    return () => {
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [token])

  if (missing) {
    return (
      <section aria-label="Your order">
        <h1>Order not found</h1>
        <p>Please check the link in your email.</p>
        <a className="btn btn-secondary" href="/">Back to the shop</a>
      </section>
    )
  }

  const unpaid = order && order.payment_status === 'pending' && order.status !== 'cancelled'
  const offline = unpaid && order.payment_mode === 'offline'
  const waiting = unpaid && !offline
  const contact = order?.contact
  return (
    <section aria-label="Your order">
      <h1>{order ? `Order ${order.order_no}` : 'Your order'}</h1>
      {!order && !problem && <p role="status">Loading your order…</p>}
      {offline && (
        <div className="offline-payment">
          <p className="estimate-price">
            <span className="estimate-label">To pay</span> {formatPrice(order.total)}
          </p>
          <p>Order received. We'll message you on WhatsApp to collect payment (UPI or bank transfer), then start
            making it.</p>
          {contact?.whatsapp && (
            <a className="btn btn-primary" href={whatsappLink(contact.whatsapp, order.order_no, order.total)}
              target="_blank" rel="noopener">
              Message us on WhatsApp
            </a>
          )}
          {contact?.instagram && (
            <a className="btn btn-secondary" href={`https://instagram.com/${contact.instagram}`} target="_blank"
              rel="noopener">
              Instagram @{contact.instagram}
            </a>
          )}
          {order.unpaid_days ? (
            <p className="muted">An order not paid within {order.unpaid_days} days is cancelled.</p>
          ) : null}
          <p className="muted">Keep this link to check your order any time.</p>
        </div>
      )}
      {waiting && !gaveUp && <p role="status">Confirming your payment with the bank… This usually takes a few seconds.</p>}
      {waiting && gaveUp && (
        <p>We have not heard from the bank yet. If you paid, you will get an email as soon as it arrives; nothing
          more to do here.</p>
      )}
      {order && order.status === 'cancelled' && (
        <p>This order was cancelled{order.payment_status === 'pending' ? ' because it was not paid' : ''}.</p>
      )}
      {order && order.payment_status === 'refunded' && (
        <p>
          <span className="estimate-label">Refunded</span> {formatPrice(order.total)}. The money goes back the way
          you paid, usually within a week.
        </p>
      )}
      {order && order.payment_status !== 'pending' && order.payment_status !== 'refunded' && order.status !== 'cancelled' && (
        <>
          <p className="estimate-price">
            <span className="estimate-label">Paid</span> {formatPrice(order.total)}
          </p>
          <p>{STATUS_TEXT[order.status] ?? 'Thank you for your order.'}</p>
          <p className="muted">We have emailed you the details. Keep this link to check your order any time.</p>
        </>
      )}
      {problem && <p className="problem" role="alert">{problem}</p>}
    </section>
  )
}
