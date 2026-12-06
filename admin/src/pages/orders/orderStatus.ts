import type { OrderDetail, OrderStatus, PaymentStatus } from '../../api/types'

export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  new: 'New',
  confirmed: 'Confirmed',
  in_production: 'In production',
  ready: 'Ready to pack',
  shipped: 'Shipped',
  delivered: 'Delivered',
  cancelled: 'Cancelled',
  returned: 'Returned',
}

export const PAYMENT_LABELS: Record<PaymentStatus, string> = {
  pending: 'Pending',
  paid: 'Paid',
  refunded: 'Refunded',
  cod: 'Cash on delivery',
}

/** An order can be cancelled until it ships (docs/06 "Key actions"). */
export const CANCELLABLE: OrderStatus[] = ['new', 'confirmed', 'in_production', 'ready']

/** How a paid order was paid (payment_method). */
export const METHOD_LABELS: Record<string, string> = {
  upi: 'UPI',
  bank: 'Bank transfer',
  cash: 'Cash',
  other: 'Other',
  razorpay: 'Razorpay (online)',
}

/** May this order's payment be recorded by hand? Pending, not cancelled, and no Razorpay order (the webhook
 * records those). */
export function canRecordPayment(o: OrderDetail): boolean {
  return o.payment_status === 'pending' && o.status !== 'cancelled' && !o.payment_ref
}
