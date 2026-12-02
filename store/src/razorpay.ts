/**
 * Razorpay Checkout (checkout.js): the payment window. We never see card or UPI details; Razorpay tells the
 * server through its signed webhook, so the outcome here only decides what the customer sees next.
 */
import type { Checkout } from './api/orders'

const SCRIPT = 'https://checkout.razorpay.com/v1/checkout.js'
/** Seconds the window stays open: an old window must not be able to pay hours later (docs/06). */
export const PAYMENT_TIMEOUT_S = 900

export type PaymentOutcome = 'paid' | 'dismissed' | 'failed'

interface RazorpayInstance {
  open: () => void
  on: (event: string, handler: (response: unknown) => void) => void
}

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance
  }
}

let loading: Promise<NonNullable<Window['Razorpay']>> | null = null

function loadScript(): Promise<NonNullable<Window['Razorpay']>> {
  if (window.Razorpay) return Promise.resolve(window.Razorpay)
  loading ??= new Promise((resolve, reject) => {
    const tag = document.createElement('script')
    tag.src = SCRIPT
    tag.async = true
    const fail = () => {
      loading = null // the next Pay may try again
      tag.remove()
      reject(new Error('The payment window could not load. Check your connection and try again.'))
    }
    tag.onload = () => (window.Razorpay ? resolve(window.Razorpay) : fail())
    tag.onerror = fail
    document.head.appendChild(tag)
  })
  return loading
}

/**
 * Open the payment window for a placed order. Resolves `paid` when Razorpay reports a payment, else once the
 * window is closed: `failed` if an attempt failed in it, `dismissed` if none did. A failed attempt does not end
 * it: Razorpay keeps the window open so the customer can try another way.
 */
export async function pay(checkout: Checkout, description: string): Promise<PaymentOutcome> {
  const Razorpay = await loadScript()
  return new Promise((resolve) => {
    let settled = false
    let attemptFailed = false
    const finish = (outcome: PaymentOutcome) => {
      if (!settled) {
        settled = true
        resolve(outcome)
      }
    }
    const window_ = new Razorpay({
      key: checkout.key_id,
      order_id: checkout.razorpay_order_id,
      amount: checkout.amount,
      currency: checkout.currency,
      name: 'Mr. ST Makes',
      description,
      prefill: checkout.prefill,
      notes: { order_no: checkout.order_no },
      timeout: PAYMENT_TIMEOUT_S,
      theme: { color: '#1f1f1f' },
      handler: () => finish('paid'),
      modal: { ondismiss: () => finish(attemptFailed ? 'failed' : 'dismissed'), escape: true },
    })
    window_.on('payment.failed', () => {
      attemptFailed = true // the window stays open: another try may still pay
    })
    window_.open()
  })
}
