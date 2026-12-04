/** Website orders (docs/06 "POST /store/orders/"): place an order from a quote, follow its status. */
import { api } from './client'
import type { Contact, PaymentMode } from './payment'

export interface Address {
  line1: string
  line2: string
  city: string
  state: string
  pin: string
}

export interface NewOrder {
  quote: string
  name: string
  phone: string
  email: string
  address: Address
  photo_consent: true
  turnstile_token: string
}

export interface Checkout {
  order_no: string
  public_token: string
  status: string
  payment_status: string
  total: string
  /** offline: no payment window; the shop collects the payment on WhatsApp or Instagram */
  payment_mode: PaymentMode
  contact: Contact
  razorpay_order_id: string
  /** empty with the development gateway: no payment window then */
  key_id: string
  amount: number
  currency: string
  prefill: { name: string; email: string; contact: string }
}

export type PaymentStatus = 'pending' | 'paid' | 'refunded' | 'cod'

export interface OrderStatus {
  order_no: string
  status: string
  payment_status: PaymentStatus
  total: string
  placed_at: string
  payment_mode?: PaymentMode
  /** how to pay, while an offline order is unpaid */
  contact?: Contact | null
  /** an unpaid offline order is cancelled after this many days (0: never) */
  unpaid_days?: number | null
}

export const orders = {
  create: (body: NewOrder) => api.post<Checkout>('/store/orders/', body),
  get: (token: string, signal?: AbortSignal) => api.get<OrderStatus>(`/store/orders/${token}/`, { signal }),
}
