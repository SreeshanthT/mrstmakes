/** How website orders are paid now (docs/06 "GET /store/payment/"). */
import { api } from './client'

export type PaymentMode = 'offline' | 'razorpay'

export interface Contact {
  /** digits with the country code, or empty */
  whatsapp: string
  /** the handle without @, or empty */
  instagram: string
}

export interface PaymentOptions extends Contact {
  mode: PaymentMode
}

export const payment = {
  options: (signal?: AbortSignal) => api.get<PaymentOptions>('/store/payment/', { signal }),
}

/** A WhatsApp link with the order already written, so the shop knows which order to collect for. */
export function whatsappLink(number: string, orderNo: string, total: string): string {
  const text = `Hello! I placed order ${orderNo} (Rs ${total}) on the website. How do I pay?`
  return `https://wa.me/${number}?text=${encodeURIComponent(text)}`
}
