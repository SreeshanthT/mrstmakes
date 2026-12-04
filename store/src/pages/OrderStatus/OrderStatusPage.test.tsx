import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { OrderStatus } from '../../api/orders'
import { mockApi } from '../../test/api'
import OrderStatusPage, { ORDER_POLL_LIMIT_MS, ORDER_POLL_MS } from './OrderStatusPage'

const TOKEN = '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4'
const order = (over: Partial<OrderStatus> = {}): OrderStatus => ({
  order_no: 'MST-10001', status: 'new', payment_status: 'pending', total: '349.00',
  placed_at: '2026-12-02T10:00:00Z', ...over,
})

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
afterEach(() => {
  vi.useRealTimers()
  window.history.pushState(null, '', '/')
})

describe('order status page', () => {
  it('waits for the payment, then shows it paid and stops asking', async () => {
    const replies = [order(), order(), order({ payment_status: 'paid', status: 'in_production' })]
    let n = 0
    const { calls } = mockApi({ [`GET /store/orders/${TOKEN}/`]: () => ({ body: replies[Math.min(n++, 2)] }) })
    render(<OrderStatusPage token={TOKEN} />)
    expect(await screen.findByText(/Confirming your payment/)).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_MS))
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_MS))
    expect(await screen.findByText('We are making your lithophane.', { exact: false })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Order MST-10001' })).toBeInTheDocument()
    const asked = calls.length
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_MS * 5))
    expect(calls).toHaveLength(asked)
  })

  it('stops after a while and says the email will follow', async () => {
    const { calls } = mockApi({ [`GET /store/orders/${TOKEN}/`]: { body: order() } })
    render(<OrderStatusPage token={TOKEN} />)
    await screen.findByText(/Confirming your payment/)
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_LIMIT_MS + ORDER_POLL_MS))
    expect(await screen.findByText(/you will get an email/)).toBeInTheDocument()
    const asked = calls.length
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_MS * 5))
    expect(calls).toHaveLength(asked)
  })

  it('shows a cancelled order', async () => {
    mockApi({ [`GET /store/orders/${TOKEN}/`]: { body: order({ status: 'cancelled' }) } })
    render(<OrderStatusPage token={TOKEN} />)
    expect(await screen.findByText(/cancelled because it was not paid/)).toBeInTheDocument()
  })

  it('says when the order is not found', async () => {
    mockApi({})
    render(<OrderStatusPage token={TOKEN} />)
    expect(await screen.findByRole('heading', { name: 'Order not found' })).toBeInTheDocument()
  })
})

describe('pages by path', () => {
  it('opens the order page from the email link', async () => {
    mockApi({ [`GET /store/orders/${TOKEN}/`]: { body: order({ payment_status: 'paid' }) } })
    window.history.pushState(null, '', `/orders/${TOKEN}`)
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Order MST-10001' })).toBeInTheDocument()
  })

  it('opens the privacy page', () => {
    mockApi({})
    window.history.pushState(null, '', '/privacy')
    render(<App />)
    expect(screen.getByRole('heading', { name: 'Privacy and terms' })).toBeInTheDocument()
    expect(screen.getByText(/deleted once the\s+return window/)).toBeInTheDocument()
  })

  it('an unpaid offline order says how to pay and does not keep asking', async () => {
    const offline = order({ payment_mode: 'offline', unpaid_days: 7,
      contact: { whatsapp: '919876543210', instagram: 'mrstmakes' } })
    const { calls } = mockApi({ [`GET /store/orders/${TOKEN}/`]: { body: offline } })
    render(<OrderStatusPage token={TOKEN} />)
    expect(await screen.findByText(/We'll message you on WhatsApp to collect payment/)).toBeInTheDocument()
    expect(screen.queryByText(/Confirming your payment/)).not.toBeInTheDocument()
    const wa = screen.getByRole('link', { name: 'Message us on WhatsApp' })
    expect(wa.getAttribute('href')).toContain('https://wa.me/919876543210?text=')
    expect(decodeURIComponent(wa.getAttribute('href')!)).toContain('order MST-10001 (Rs 349.00)')
    expect(screen.getByRole('link', { name: 'Instagram @mrstmakes' })).toHaveAttribute('href', 'https://instagram.com/mrstmakes')
    expect(screen.getByText('An order not paid within 7 days is cancelled.')).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(ORDER_POLL_MS * 5))
    expect(calls).toHaveLength(1)
  })

  it('an offline order without contacts set still says it was received', async () => {
    mockApi({ [`GET /store/orders/${TOKEN}/`]: { body: order({ payment_mode: 'offline', contact: null, unpaid_days: 0 }) } })
    render(<OrderStatusPage token={TOKEN} />)
    expect(await screen.findByText(/Order received/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /WhatsApp/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/is cancelled/)).not.toBeInTheDocument()
  })
})
