import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { DesignRow, Product } from '../../api/types'
import { mockApi, page, type Call } from '../../test/api'
import { OWNER, renderApp, SUPPORT } from '../../test/render'

const MOON: DesignRow = {
  id: 7, sku: 'DSN-0001', name: 'Moon', category: 'lithophane', tracking_level: 'unit', base_price: '0.00',
  reorder_level: 0, active: true, is_design: true, store_published: true, store_description: 'Soft glow.',
  design_image_url: 'https://files.test/moon.png', store_featured: true, store_sort: 2, ready_sizes: 3,
  from_price: '299.00',
}
const STAR: DesignRow = { ...MOON, id: 8, sku: 'DSN-0002', name: 'Star', store_published: false, store_featured: false,
  design_image_url: null, ready_sizes: 0, from_price: null }

describe('ready-made designs', () => {
  it('lists the lithophane designs with sizes, price and where they show', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /products/designs/': { body: page([MOON, STAR]) } })
    renderApp('/designs', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Lithophane designs' })
    expect(within(screen.getByRole('navigation', { name: 'Product line' })).getByRole('link', { name: 'Lithophane' }))
      .toHaveAttribute('aria-current', 'page')
    expect(within(table).getByRole('link', { name: 'Moon' })).toHaveAttribute('href', '/designs/lithophane/7')
    const moon = within(table).getByRole('link', { name: 'Moon' }).closest('tr')!
    expect(moon).toHaveTextContent('3')
    expect(moon).toHaveTextContent('299')
    expect(moon).toHaveTextContent('On sale')
    expect(moon).toHaveTextContent('Trending #2')
    expect(within(table).getByRole('link', { name: 'Star' }).closest('tr')).toHaveTextContent('Hidden')
    // the menu has it under Store
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Ready-made designs' }))
      .toHaveClass('active')
  })

  it('creates a design by name and opens it', async () => {
    const made: Product = { ...MOON, id: 9, sku: 'DSN-0003', name: 'Elephant', store_published: false,
      store_featured: false, design_image_url: null }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/designs/': { body: page([]) },
      'POST /products/designs/': () => ({ status: 201, body: made }),
      'GET /products/9/': { body: made },
      'GET /products/9/design-slices/': { body: [] },
    })
    const { user } = renderApp('/designs', { token: 't' })
    expect(await screen.findByText(/No designs yet/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'New design' }))
    await user.type(screen.getByLabelText('Name'), '  Elephant ')
    await user.type(screen.getByLabelText('Store description'), 'A gentle giant.')
    await user.click(screen.getByRole('button', { name: 'Create design' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Elephant' })).toBeInTheDocument()
    expect(calls.find((c: Call) => c.method === 'POST')!.body).toEqual({ name: 'Elephant', store_description: 'A gentle giant.' })
    expect(screen.getByRole('region', { name: 'Store design' })).toBeInTheDocument()
  })

  it('shows the list without New design to staff who may only look', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /products/designs/': { body: page([MOON]) } })
    renderApp('/designs', { token: 't' })
    expect(await screen.findByRole('link', { name: 'Moon' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New design' })).not.toBeInTheDocument()
  })

  it('puts a design on the home page and sets its position', async () => {
    let moon: Product = { ...MOON, store_featured: false, store_sort: 0 }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/7/': () => ({ body: moon }),
      'GET /products/7/design-slices/': { body: [] },
      'PATCH /products/7/': (c: Call) => {
        moon = { ...moon, ...(c.body as object) }
        return { body: moon }
      },
    })
    const { user } = renderApp('/designs/lithophane/7', { token: 't' })
    const home = await screen.findByRole('checkbox', { name: 'Show on the store home page (Trending)' })
    await user.click(home)
    await waitFor(() => expect(home).toBeChecked())
    const position = screen.getByLabelText('Position')
    await user.clear(position)
    await user.type(position, '4')
    await user.tab()
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body))
      .toEqual([{ store_featured: true }, { store_sort: 4 }]))
    // not a whole number from 0: back to the saved position, nothing sent
    const saved = await screen.findByDisplayValue('4')
    await waitFor(() => expect(saved).toBeEnabled())
    await user.clear(saved)
    await user.type(saved, '-1')
    await user.tab()
    expect(screen.getByLabelText('Position')).toHaveValue(4)
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2)
  })

  it('keeps the home page switch off until the design is on sale', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/8/': { body: STAR },
      'GET /products/8/design-slices/': { body: [] },
    })
    renderApp('/designs/lithophane/8', { token: 't' })
    expect(await screen.findByRole('checkbox', { name: 'Show on the store home page (Trending)' })).toBeDisabled()
    expect(screen.getByText('Put it on sale first to show it on the home page.')).toBeInTheDocument()
  })
})
