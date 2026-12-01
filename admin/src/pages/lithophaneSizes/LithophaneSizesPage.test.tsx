import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { LithophaneSize, Product } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const A5: LithophaneSize = {
  id: 1, name: '15 x 20 cm', width_mm: '150.0', height_mm: '200.0', orientation: 'portrait',
  min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: 'Wooden stand',
  addon_price: '150.00', product: 7, product_sku: 'LITHO-A5', active: true, sort_order: 2,
}
const SMALL: LithophaneSize = {
  ...A5, id: 2, name: '10 x 10 cm', width_mm: '100.0', height_mm: '100.0', orientation: 'square', addon_name: '',
  addon_price: '0.00', active: false, sort_order: 1,
}
const LITHO: Product = {
  id: 7, sku: 'LITHO-A5', name: 'Lithophane', category: 'lithophane', tracking_level: 'unit', base_price: '0.00',
  reorder_level: 0, active: true,
}
const DINO: Product = { ...LITHO, id: 8, sku: 'DINO-01', name: 'Dino', category: 'decor', tracking_level: 'batch' }
const OLD_LITHO: Product = { ...LITHO, id: 9, sku: 'LITHO-OLD', active: false }

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /lithophane-sizes/': { body: page([SMALL, A5]) },
    'GET /products/': { body: page([LITHO, DINO, OLD_LITHO]) },
    ...extra,
  }
}

describe('lithophane sizes page', () => {
  it('lists the sizes in store order and marks the inactive ones', async () => {
    mockApi(routes(OWNER))
    renderApp('/lithophane-sizes', { token: 't' })
    const small = (await screen.findByText('10 x 10 cm')).closest('tr')!
    expect(within(small).getByText('Inactive')).toBeInTheDocument()
    const a5 = screen.getByText('15 x 20 cm').closest('tr')!
    expect(within(a5).getByText('150 × 200 mm')).toBeInTheDocument()
    expect(within(a5).getByText('Wooden stand (₹150.00)')).toBeInTheDocument()
    expect(within(a5).queryByText('Inactive')).not.toBeInTheDocument()
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows.map((r) => within(r).getAllByRole('cell')[0].textContent)).toEqual(['10 x 10 cmInactive', '15 x 20 cm'])
  })

  it('adds a size, offering only active unit-tracked lithophane products', async () => {
    let sizes = [A5]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': () => ({ body: page(sizes) }),
        'POST /lithophane-sizes/': (call: { body: unknown }) => {
          const created = { ...A5, ...(call.body as object), id: 3, product_sku: 'LITHO-A5' } as LithophaneSize
          sizes = [...sizes, created]
          return { status: 201, body: created }
        },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await screen.findByText('15 x 20 cm')
    await user.click(screen.getByRole('button', { name: 'Add size' }))
    const form = screen.getByRole('region', { name: 'Add size' })
    const picker = within(form).getByLabelText('Product')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose…', 'LITHO-A5 Lithophane'])
    await user.type(within(form).getByLabelText('Name'), ' 20 x 25 cm ')
    await user.type(within(form).getByLabelText('Width (mm)'), '200')
    await user.type(within(form).getByLabelText('Height (mm)'), '250')
    await user.selectOptions(picker, '7')
    await user.click(within(form).getByRole('button', { name: 'Add size' }))
    expect(await screen.findByText('20 x 25 cm')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      name: '20 x 25 cm', width_mm: '200', height_mm: '250', min_thickness_mm: '0.80', max_thickness_mm: '3.00',
      border_mm: '3.0', addon_name: '', addon_price: '0.00', product: 7, sort_order: '0', active: true,
    })
  })

  it('checks thickness and border in the form before sending', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const max = within(form).getByLabelText('Thickest (mm)')
    await user.clear(max)
    await user.type(max, '0.5')
    const border = within(form).getByLabelText('Border (mm)')
    await user.clear(border)
    await user.type(border, '80')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    expect(within(form).getByText('More than the minimum thickness.')).toBeInTheDocument()
    expect(within(form).getByText('The border must leave room for the picture.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('deactivates a size with PATCH and reloads the list', async () => {
    let sizes = [SMALL, A5]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': () => ({ body: page(sizes) }),
        'PATCH /lithophane-sizes/1/': () => {
          sizes = [SMALL, { ...A5, active: false }]
          return { body: sizes[1] }
        },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    await user.click(within(form).getByLabelText('Active'))
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    await screen.findByRole('button', { name: 'Add size' }) // the form closed
    const a5 = screen.getByText('15 x 20 cm').closest('tr')!
    expect(within(a5).getByText('Inactive')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ active: false }) // only what changed
  })

  it('keeps showing an inactive product the size already uses', async () => {
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': { body: page([{ ...A5, product: 9, product_sku: 'LITHO-OLD' }]) },
        'PATCH /lithophane-sizes/1/': { body: A5 },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const picker = within(form).getByLabelText('Product') as HTMLSelectElement
    expect(picker.value).toBe('9')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Choose…', 'LITHO-A5 Lithophane', 'LITHO-OLD Lithophane (inactive)',
    ])
    const price = within(form).getByLabelText('Add-on price (₹)')
    await user.clear(price)
    await user.type(price, '175')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    await screen.findByRole('button', { name: 'Add size' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ addon_price: '175' }) // the product is left alone
  })

  it('checks the 256 mm limit before sending', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add size' }))
    const form = screen.getByRole('region', { name: 'Add size' })
    await user.type(within(form).getByLabelText('Name'), 'Huge')
    await user.type(within(form).getByLabelText('Width (mm)'), '300')
    await user.type(within(form).getByLabelText('Height (mm)'), '0')
    await user.selectOptions(within(form).getByLabelText('Product'), '7')
    await user.click(within(form).getByRole('button', { name: 'Add size' }))
    expect(within(form).getAllByText('Between 0 and 256 mm.')).toHaveLength(2)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows the API field errors under the fields', async () => {
    mockApi(
      routes(OWNER, {
        'PATCH /lithophane-sizes/1/': apiError(400, 'duplicate_name', 'A size called 10 x 10 cm already exists.', {
          name: ['A size with this name already exists (any case).'],
        }),
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const name = within(form).getByLabelText('Name')
    await user.clear(name)
    await user.type(name, '10 x 10 cm')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    expect(await within(form).findByText('A size with this name already exists (any case).')).toBeInTheDocument()
  })

  it('lets the Production Manager read but not add or edit', async () => {
    const { calls } = mockApi(routes(PRODUCTION))
    renderApp('/lithophane-sizes', { token: 't' })
    await screen.findByText('15 x 20 cm')
    expect(screen.queryByRole('button', { name: 'Add size' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Edit size/ })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.startsWith('/products/'))).toBe(false)
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Lithophane sizes' }))
      .toBeInTheDocument()
  })

  it('is hidden from Support', async () => {
    mockApi(routes(SUPPORT))
    renderApp('/lithophane-sizes', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Lithophane sizes' }))
      .not.toBeInTheDocument()
  })
})
