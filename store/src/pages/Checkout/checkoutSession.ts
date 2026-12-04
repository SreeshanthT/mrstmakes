/** An order placed in this tab but not paid yet, so a reload offers Pay now instead of the form again (the
 * server only repeats an order for exactly the same details). Lives as long as the tab, like the quote. */
import type { Checkout } from '../../api/orders'
import type { CheckoutValues } from './validate'

const KEY = 'msm.store.checkout'

export interface PlacedOrder {
  quoteToken: string
  checkout: Checkout
  values: CheckoutValues
}

export function readPlaced(quoteToken: string): PlacedOrder | null {
  try {
    const raw = window.sessionStorage.getItem(KEY)
    const value = raw ? (JSON.parse(raw) as Partial<PlacedOrder>) : null
    if (!value || value.quoteToken !== quoteToken || !value.checkout || !value.values) return null
    if (typeof value.checkout.public_token !== 'string' || typeof value.checkout.razorpay_order_id !== 'string')
      return null
    return value as PlacedOrder
  } catch {
    return null // storage blocked or garbled: the form again
  }
}

export function savePlaced(order: PlacedOrder | null): void {
  try {
    if (order) window.sessionStorage.setItem(KEY, JSON.stringify(order))
    else window.sessionStorage.removeItem(KEY)
  } catch {
    // private mode: Pay now still works until a reload
  }
}
