import type { OrderStatus, PaymentStatus } from '../../api/types'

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
