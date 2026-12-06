import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockApi } from '../../test/api'
import ShopPage from './ShopPage'
import ShopProductPage from './ShopProductPage'

const DINO = { sku: 'DSK-001', name: 'Desk dino', category: 'decor', price: '499.00', image_url: '/m/d.png',
  image_alt: 'Dino', in_stock: true }
const STAND = { sku: 'STAND-1-P', name: 'Desk stand', category: 'accessory', price: '199.00', image_url: '/m/s.png',
  image_alt: 'Stand', in_stock: false }

describe('the shop (#338)', () => {
  it('lists the products with their price and stock, and filters by category', async () => {
    const { calls } = mockApi({
      'GET /store/shop/': { body: { categories: ['decor', 'accessory'], products: [STAND, DINO] } },
      'GET /store/shop/?category=decor': { body: { categories: ['decor', 'accessory'], products: [DINO] } },
    })
    const user = userEvent.setup()
    render(<ShopPage />)
    const grid = await screen.findByRole('list', { name: 'Products' })
    expect(within(grid).getByRole('link', { name: /Desk dino/ })).toHaveAttribute('href', '/shop/DSK-001')
    expect(within(grid).getByText('Out of stock')).toBeInTheDocument()
    expect(grid).toHaveTextContent('₹499')
    await user.click(screen.getByRole('button', { name: 'Decor' }))
    expect(await screen.findByRole('list', { name: 'Products' })).not.toHaveTextContent('Desk stand')
    expect(calls.some((c) => c.query === 'category=decor')).toBe(true)
  })

  it('shows one product: photos, specs, price and stock', async () => {
    mockApi({ 'GET /store/shop/DSK-001/': { body: { ...DINO, description: 'A desk dinosaur.',
      specs: [{ label: 'Size', value: '8 cm' }], images: [{ url: '/m/d.png', alt: 'Dino' }, { url: '/m/e.png', alt: 'Back' }],
      few_left: true } } })
    const user = userEvent.setup()
    render(<ShopProductPage sku="DSK-001" />)
    expect(await screen.findByRole('heading', { name: 'Desk dino' })).toBeInTheDocument()
    expect(screen.getByText('In stock: only a few left.')).toBeInTheDocument()
    expect(screen.getByText('8 cm')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Photo 2: Back' }))
    expect(screen.getByRole('button', { name: 'Photo 2: Back' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('says when a product is not in the shop', async () => {
    mockApi({})
    render(<ShopProductPage sku="GONE" />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('says when a category could not load, and tries again', async () => {
    let fail = true
    mockApi({
      'GET /store/shop/': { body: { categories: ['decor', 'accessory'], products: [STAND, DINO] } },
      'GET /store/shop/?category=decor': () => (fail
        ? { status: 429, body: { error: { code: 'throttled', message: 'Slow down', fields: {} } } }
        : { body: { categories: ['decor', 'accessory'], products: [DINO] } }),
    })
    const user = userEvent.setup()
    render(<ShopPage />)
    await screen.findByRole('list', { name: 'Products' })
    await user.click(screen.getByRole('button', { name: 'Decor' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Products' })).toHaveTextContent('Desk dino')
  })
})
