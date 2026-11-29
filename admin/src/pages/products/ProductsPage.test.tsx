import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Product, ProductPart } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, PRODUCTION_PERMS, renderApp } from '../../test/render'

const DINO: Product = {
  id: 3, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '499.00',
  reorder_level: 0, active: true,
}
const LEG: ProductPart = {
  id: 11, product: 3, name: 'Leg', qty_per_product: 4, weight_g: '5.00', active: true,
  aliases: [{ id: 21, part: 11, alias: 'dino_v3_foot', created_at: '2026-11-28T10:00:00Z' }],
}

describe('products and parts', () => {
  it('lists products and adds one', async () => {
    let products = [DINO]
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /products/': () => ({ body: page(products) }),
      'POST /products/': (c: Call) => {
        products = [...products, { ...DINO, id: 4, ...(c.body as object) } as Product]
        return { status: 201, body: products[1] }
      },
    })
    const { user } = renderApp('/products', { token: 't' })
    expect(await screen.findByRole('link', { name: 'DINO-01' })).toHaveAttribute('href', '/products/3')
    await user.click(screen.getByRole('button', { name: 'Add product' }))
    await user.type(screen.getByLabelText('SKU'), 'CAT-01')
    await user.type(screen.getByLabelText('Name'), 'Cat')
    await user.click(screen.getByRole('button', { name: 'Save product' }))
    expect(await screen.findByRole('link', { name: 'CAT-01' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      sku: 'CAT-01', name: 'Cat', category: 'toy', tracking_level: 'batch',
    })
  })

  it('adds and edits parts, forgets a name, and shows a duplicate name', async () => {
    let parts = [LEG]
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /products/3/': { body: DINO },
      'GET /products/3/parts/': () => ({ body: parts }),
      'POST /products/3/parts/': (c: Call) => {
        const body = c.body as { name: string }
        if (body.name.toLowerCase() === 'leg') {
          return apiError(400, 'duplicate_name', 'DINO-01 already has a part called Leg.', {
            name: ['A part with this name already exists (any case).'],
          })
        }
        parts = [...parts, { ...LEG, id: 12, aliases: [], ...(c.body as object) } as ProductPart]
        return { status: 201, body: parts[1] }
      },
      'PATCH /parts/11/': (c: Call) => {
        parts = [{ ...LEG, ...(c.body as object) } as ProductPart]
        return { body: parts[0] }
      },
      'DELETE /aliases/21/': () => {
        parts = [{ ...parts[0], aliases: [] }]
        return { status: 204 }
      },
    })
    const { user } = renderApp('/products/3', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Parts' })
    expect(within(table).getByText('× 4')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add part' }))
    await user.type(screen.getByLabelText('Part name'), 'LEG')
    await user.click(screen.getByRole('button', { name: 'Save part' }))
    expect(await screen.findByText('A part with this name already exists (any case).')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Part name'))
    await user.type(screen.getByLabelText('Part name'), 'Head')
    await user.click(screen.getByRole('button', { name: 'Save part' }))
    expect(await within(table).findByText('Head')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Edit part Leg' }))
    await user.clear(screen.getByLabelText('Pieces in one product'))
    await user.type(screen.getByLabelText('Pieces in one product'), '2')
    await user.click(screen.getByRole('button', { name: 'Save part' }))
    expect(await within(table).findByText('× 2')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ qty_per_product: 2 })
    await user.click(screen.getByRole('button', { name: 'Forget dino_v3_foot' }))
    expect(await screen.findByText('—')).toBeInTheDocument()
  })

  it('says a lithophane product has no parts', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/5/': { body: { ...DINO, id: 5, tracking_level: 'unit' } },
      'GET /products/5/parts/': { body: [] },
    })
    renderApp('/products/5', { token: 't' })
    expect(await screen.findByText(/tracked per unit: it has no parts/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add part' })).not.toBeInTheDocument()
  })

  it('is hidden without the parts permission', async () => {
    const noParts = PRODUCTION_PERMS.filter((p) => !p.includes('productpart'))
    mockApi({
      'GET /me/': { body: { ...PRODUCTION, permissions: noParts } },
      'GET /dashboard/': { body: { role: 'Production Manager' } },
      'GET /printers/': { body: page([]) },
      'GET /products/': { body: page([]) },
    })
    renderApp('/products', { token: 't' })
    expect(await screen.findByRole('navigation', { name: 'Main' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Products' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Products' })).not.toBeInTheDocument()
  })
})
