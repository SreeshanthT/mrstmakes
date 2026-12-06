import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockApi } from '../../test/api'
import AddToCart from './AddToCart'

describe('add to cart (#339, #340)', () => {
  it('says which lines went in when one fails, and adds only the rest on a retry', async () => {
    let standGone = true
    const { calls } = mockApi({
      'POST /store/cart/': (c) => ((c.body as { product?: string }).product && standGone
        ? { status: 404, body: { error: { code: 'not_found', message: 'Product not found.', fields: {} } } }
        : { status: 201, body: { lines: [], total: '0', can_checkout: false } }),
    })
    const user = userEvent.setup()
    render(<AddToCart lines={[{ quote: 'q-1' }, { product: 'STAND-1-P', qty: 1 }]} label="Add both" />)
    await user.click(screen.getByRole('button', { name: 'Add both' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The first item is in your cart; the rest could not be added')
    standGone = false
    await user.click(screen.getByRole('button', { name: 'Add both' }))
    expect(await screen.findByText(/Added to your cart/)).toBeInTheDocument()
    expect(calls.map((c) => c.body)).toEqual([{ quote: 'q-1' }, { product: 'STAND-1-P', qty: 1 },
      { product: 'STAND-1-P', qty: 1 }])  // the quote is not sent twice
  })
})
