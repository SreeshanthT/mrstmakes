import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Checkout } from './api/orders'
import { PAYMENT_TIMEOUT_S, pay } from './razorpay'

const CHECKOUT: Checkout = {
  order_no: 'MST-10001', public_token: '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4', status: 'new',
  payment_status: 'pending', total: '349.00', payment_mode: 'razorpay', contact: { whatsapp: '', instagram: '' },
  razorpay_order_id: 'order_RZP1', key_id: 'rzp_test_abc',
  amount: 34900, currency: 'INR', prefill: { name: 'Anu', email: 'anu@example.com', contact: '9847012345' },
}

type Options = Record<string, unknown> & {
  handler: () => void
  modal: { ondismiss: () => void }
}

/** A stand-in for Razorpay's constructor: records the options, lets the test play the customer. */
function fakeRazorpay() {
  const seen: { options?: Options; events: Record<string, () => void>; opened: number } = { events: {}, opened: 0 }
  window.Razorpay = class {
    constructor(options: Record<string, unknown>) {
      seen.options = options as Options
    }

    on(event: string, handler: () => void) {
      seen.events[event] = handler
    }

    open() {
      seen.opened += 1
    }
  } as unknown as NonNullable<Window['Razorpay']>
  return seen
}

afterEach(() => {
  delete window.Razorpay
})

describe('razorpay checkout', () => {
  it('opens the window for the order with a 15-minute limit', async () => {
    const seen = fakeRazorpay()
    const outcome = pay(CHECKOUT, 'Lithophane 10 x 15 cm')
    await vi.waitFor(() => expect(seen.opened).toBe(1))
    expect(seen.options).toMatchObject({
      key: 'rzp_test_abc', order_id: 'order_RZP1', amount: 34900, currency: 'INR', timeout: PAYMENT_TIMEOUT_S,
      description: 'Lithophane 10 x 15 cm', prefill: CHECKOUT.prefill,
    })
    expect(PAYMENT_TIMEOUT_S).toBe(900)
    seen.options!.handler()
    await expect(outcome).resolves.toBe('paid')
  })

  it('a failed attempt is not the end: paying again in the same window counts', async () => {
    const seen = fakeRazorpay()
    const outcome = pay(CHECKOUT, 'x')
    await vi.waitFor(() => expect(seen.opened).toBe(1))
    seen.events['payment.failed']()
    seen.options!.handler()
    seen.options!.modal.ondismiss() // Razorpay may still call it; the first outcome stays
    await expect(outcome).resolves.toBe('paid')
  })

  it('closing after a failed attempt is failed; closing without one is dismissed', async () => {
    let seen = fakeRazorpay()
    let outcome = pay(CHECKOUT, 'x')
    await vi.waitFor(() => expect(seen.opened).toBe(1))
    seen.events['payment.failed']()
    seen.options!.modal.ondismiss()
    await expect(outcome).resolves.toBe('failed')

    seen = fakeRazorpay()
    outcome = pay(CHECKOUT, 'x')
    await vi.waitFor(() => expect(seen.opened).toBe(1))
    seen.options!.modal.ondismiss()
    await expect(outcome).resolves.toBe('dismissed')
  })

  it('says so when the script cannot load', async () => {
    const append = vi.spyOn(document.head, 'appendChild').mockImplementation((node) => {
      setTimeout(() => (node as HTMLScriptElement).onerror?.(new Event('error')), 0)
      return node
    })
    await expect(pay(CHECKOUT, 'x')).rejects.toThrow('could not load')
    append.mockRestore()
  })
})
