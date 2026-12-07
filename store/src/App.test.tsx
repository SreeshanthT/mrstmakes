import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import App from './App'
import type { LithophaneOptions } from './api/types'
import { apiError, mockApi } from './test/api'

const OPTIONS: LithophaneOptions = {
  currency: 'INR',
  turnaround_days: 7,
  sizes: [
    {
      id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait',
      min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '',
      from_price: '219.00',
    },
    {
      id: 1, name: '15 x 20 cm', width_mm: '150.0', height_mm: '200.0', orientation: 'portrait',
      min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: 'Wooden stand',
      from_price: '1249.00',
    },
  ],
}

describe('store shell', () => {
  // the lithophane shop is "Your photo" (#301); the home page has its own tests
  beforeEach(() => window.history.pushState(null, '', '/photo/lithophane'))

  it('shows the sizes from the API with their "from" prices', async () => {
    const { calls } = mockApi({ 'GET /store/lithophane/options/': { body: OPTIONS } })
    render(<App />)
    const list = await screen.findByRole('list', { name: 'Sizes' })
    const cards = within(list).getAllByRole('listitem')
    expect(cards.map((c) => c.querySelector('.size-name')?.textContent)).toEqual(['10 x 15 cm', '15 x 20 cm'])
    expect(within(cards[0]).getByText('from ₹219')).toBeInTheDocument()
    expect(within(cards[1]).getByText('from ₹1,249')).toBeInTheDocument()
    expect(within(cards[1]).getByText('With wooden stand')).toBeInTheDocument()
    expect(screen.getByText(/about 7 days/)).toBeInTheDocument()
    // the header's cart count (#339) asks for the cart too
    expect(calls.filter((c) => c.path !== '/store/cart/')).toEqual([{ method: 'GET', path: '/store/lithophane/options/', body: undefined }])
  })

  it('shows a plain message and a retry when the API fails', async () => {
    let fail = true
    mockApi({
      'GET /store/lithophane/options/': () =>
        fail ? apiError(429, 'throttled', 'Request was throttled.') : { body: OPTIONS },
    })
    render(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many tries')
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Sizes' })).toBeInTheDocument()
  })

  it('says so when a size has no price yet', async () => {
    mockApi({
      'GET /store/lithophane/options/': { body: { ...OPTIONS, sizes: [{ ...OPTIONS.sizes[0], from_price: null }] } },
    })
    render(<App />)
    expect(await screen.findByText('Price not available right now')).toBeInTheDocument()
  })
})
