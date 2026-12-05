import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Component } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const LED: Component = { id: 1, name: 'LED strip', unit: 'm', unit_cost: '40.00', notes: '5 V warm white', active: true }
const OLD: Component = { id: 2, name: 'Battery holder', unit: 'pc', unit_cost: '9.00', notes: '', active: false }

describe('components page', () => {
  it('lists components with their cost, adds one and changes a cost', async () => {
    let rows = [OLD, LED]
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /components/': () => ({ body: page(rows) }),
      'POST /components/': (c: Call) => {
        const made = { ...LED, ...(c.body as object), id: 3 } as Component
        rows = [...rows, made]
        return { status: 201, body: made }
      },
      'PATCH /components/1/': (c: Call) => {
        rows = rows.map((r) => (r.id === 1 ? { ...r, ...(c.body as object) } as Component : r))
        return { body: rows.find((r) => r.id === 1) }
      },
    })
    const { user } = renderApp('/components', { token: 't' })
    const led = (await screen.findByRole('cell', { name: 'LED strip' })).closest('tr')!
    expect(within(led).getByText('₹40.00')).toBeInTheDocument()
    expect(within(led).getByText('per metre')).toBeInTheDocument()
    expect(within(screen.getByRole('cell', { name: 'Battery holder Inactive' })).getByText('Inactive')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).toHaveTextContent('Components')

    await user.click(screen.getByRole('button', { name: 'Add component' }))
    const form = screen.getByRole('region', { name: 'Add component' })
    await user.type(within(form).getByLabelText('Name'), ' USB-C port ')
    await user.type(within(form).getByLabelText('Cost per piece (₹)'), '12')
    await user.click(within(form).getByRole('button', { name: 'Add component' }))
    expect(await screen.findByRole('cell', { name: 'USB-C port' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ name: 'USB-C port', unit: 'pc', unit_cost: '12',
      notes: '', active: true })

    await user.click(screen.getByRole('button', { name: 'Edit LED strip' }))
    const edit = screen.getByRole('region', { name: 'Edit LED strip' })
    await user.clear(within(edit).getByLabelText('Cost per metre (₹)'))
    await user.type(within(edit).getByLabelText('Cost per metre (₹)'), '42.50')
    await user.click(within(edit).getByRole('button', { name: 'Save component' }))
    expect(await screen.findByText('₹42.50')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ unit_cost: '42.50' })
  })

  it('shows the API field errors on the form', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /components/': { body: page([LED]) },
      'POST /components/': apiError(400, 'duplicate_name', 'A component called led strip already exists.',
        { name: ['A component with this name already exists (any case).'] }),
    })
    const { user } = renderApp('/components', { token: 't' })
    await screen.findByRole('cell', { name: 'LED strip' })
    await user.click(screen.getByRole('button', { name: 'Add component' }))
    const form = screen.getByRole('region', { name: 'Add component' })
    await user.type(within(form).getByLabelText('Name'), 'led strip')
    await user.type(within(form).getByLabelText('Cost per piece (₹)'), '1')
    await user.click(within(form).getByRole('button', { name: 'Add component' }))
    expect(await within(form).findByText('A component with this name already exists (any case).')).toBeInTheDocument()
  })

  it('lets Production see the list without costs or editing', async () => {
    const { unit_cost: _, ...noCost } = LED
    void _
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /components/': { body: page([noCost]) } })
    renderApp('/components', { token: 't' })
    await screen.findByRole('cell', { name: 'LED strip' })
    expect(screen.queryByRole('columnheader', { name: 'Cost' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add component' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Edit/ })).not.toBeInTheDocument()
  })

  it('lets a role that may edit but not see costs rename without touching the cost', async () => {
    const { unit_cost: _, ...noCost } = LED
    void _
    const editor = { ...PRODUCTION, permissions: [...PRODUCTION.permissions, 'catalog.change_component'] }
    let row: object = noCost
    const { calls } = mockApi({
      'GET /me/': { body: editor },
      'GET /components/': () => ({ body: page([row]) }),
      'PATCH /components/1/': (c: Call) => {
        row = { ...row, ...(c.body as object) }
        return { body: row }
      },
    })
    const { user } = renderApp('/components', { token: 't' })
    await screen.findByRole('cell', { name: 'LED strip' })
    await user.click(screen.getByRole('button', { name: 'Edit LED strip' }))
    const edit = screen.getByRole('region', { name: 'Edit LED strip' })
    expect(within(edit).queryByLabelText(/Cost/)).not.toBeInTheDocument()
    await user.type(within(edit).getByLabelText('Name'), ' 5 m')
    await user.click(within(edit).getByRole('button', { name: 'Save component' }))
    await screen.findByRole('cell', { name: 'LED strip 5 m' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).not.toHaveProperty('unit_cost')
  })

  it('is hidden from a role without the permission', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT } })
    renderApp('/components', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Components' }))
      .not.toBeInTheDocument()
  })
})
