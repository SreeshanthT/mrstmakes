import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Spool } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const WHITE: Spool = {
  id: 1, material: 'PLA', colour: 'white', brand: 'Bambu', grams_initial: '1000.00', grams_left: '910.00',
  cost_per_kg: '900.00', opened_at: null,
}
const BLACK: Spool = { ...WHITE, id: 2, colour: 'black', grams_left: '60.00' }

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /spools/': { body: page([WHITE, BLACK]) },
    'GET /dashboard/': { body: { role: 'Owner', low_spools: [{ spool: 2, material: 'PLA', colour: 'black', grams_left: '60.00' }] } },
    ...extra,
  }
}

describe('spools page', () => {
  it('highlights the spools the dashboard reports as low', async () => {
    mockApi(routes(OWNER))
    renderApp('/spools', { token: 't' })
    const black = (await screen.findByText('black')).closest('tr')!
    expect(black).toHaveClass('row-low')
    expect(within(black).getByText('Low')).toBeInTheDocument()
    const white = screen.getByText('white').closest('tr')!
    expect(white).not.toHaveClass('row-low')
    expect(within(white).getByText('910 g')).toBeInTheDocument()
    expect(within(white).getByText('₹900.00')).toBeInTheDocument()
  })

  it('hides the cost per kg from Production but lets them add a spool', async () => {
    let spools = [WHITE]
    const { calls } = mockApi(
      routes(PRODUCTION, {
        'GET /spools/': () => ({ body: page(spools) }),
        'GET /dashboard/': { body: { role: 'Production', low_spools: [] } },
        'POST /spools/': (call: { body: unknown }) => {
          const created = { ...WHITE, ...(call.body as object), id: 3, grams_left: '1000.00' } as Spool
          spools = [...spools, created]
          return { status: 201, body: created }
        },
      }),
    )
    const { user } = renderApp('/spools', { token: 't' })
    await screen.findByText('white')
    expect(screen.queryByText('Cost per kg')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Add spool' }))
    const form = screen.getByRole('region', { name: 'Add spool' })
    await user.clear(within(form).getByLabelText('Material'))
    await user.type(within(form).getByLabelText('Material'), 'PETG')
    await user.type(within(form).getByLabelText('Colour'), 'orange')
    await user.type(within(form).getByLabelText('Cost per kg (₹)'), '950')
    expect(within(form).queryByLabelText(/grams left/i)).not.toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Add spool' }))

    expect(await screen.findByText('orange')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      material: 'PETG', colour: 'orange', brand: '', grams_initial: '1000', cost_per_kg: '950', opened_at: null,
    })
  })

  it('edits a spool without touching its grams, and reloads the list', async () => {
    let spools = [WHITE, BLACK]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /spools/': () => ({ body: page(spools) }),
        'PATCH /spools/1/': () => {
          spools = [{ ...WHITE, brand: 'eSun' }, BLACK]
          return { body: spools[0] }
        },
      }),
    )
    const { user } = renderApp('/spools', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit spool 1' }))
    const form = screen.getByRole('region', { name: 'Edit spool #1' })
    expect(within(form).getByRole('heading', { name: 'Edit spool #1' })).toHaveFocus()
    expect(within(form).queryByLabelText(/grams left/i)).not.toBeInTheDocument()
    expect(within(form).getByLabelText('Grams when full')).toHaveAttribute('readonly')
    const brand = within(form).getByLabelText('Brand')
    await user.clear(brand)
    await user.type(brand, 'eSun')
    await user.click(within(form).getByRole('button', { name: 'Save spool' }))
    expect(await screen.findByText('eSun')).toBeInTheDocument() // list reloaded
    const patch = calls.find((c) => c.method === 'PATCH')!
    expect(patch.body).toMatchObject({ brand: 'eSun', cost_per_kg: '900.00' })
    expect(patch.body).not.toHaveProperty('grams_left')
    expect(patch.body).not.toHaveProperty('grams_initial')
  })

  it('does not show or send the cost when Production edits a spool', async () => {
    const { calls } = mockApi(
      routes(PRODUCTION, {
        'GET /dashboard/': { body: { role: 'Production', low_spools: [] } },
        'PATCH /spools/1/': { body: WHITE },
      }),
    )
    const { user } = renderApp('/spools', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit spool 1' }))
    const form = screen.getByRole('region', { name: 'Edit spool #1' })
    expect(within(form).queryByLabelText('Cost per kg (₹)')).not.toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Save spool' }))
    await screen.findByRole('button', { name: 'Add spool' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).not.toHaveProperty('cost_per_kg')
  })

  it('still lists spools when the dashboard fails', async () => {
    mockApi(routes(OWNER, { 'GET /dashboard/': apiError(500, 'error', 'Server error') }))
    renderApp('/spools', { token: 't' })
    expect(await screen.findByText('black')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows a banner with retry when the list cannot load', async () => {
    let up = false
    mockApi(
      routes(OWNER, {
        'GET /spools/': () => (up ? { body: page([WHITE]) } : apiError(503, 'error', 'Service unavailable')),
      }),
    )
    const { user } = renderApp('/spools', { token: 't' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    up = true
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('white')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows field errors on the inputs', async () => {
    mockApi(
      routes(OWNER, {
        'POST /spools/': apiError(400, 'validation_error', 'Some inputs are not valid', {
          colour: ['This field may not be blank.'],
          cost_per_kg: ['A valid number is required.'],
        }),
      }),
    )
    const { user } = renderApp('/spools', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add spool' }))
    const form = screen.getByRole('region', { name: 'Add spool' })
    await user.click(within(form).getByRole('button', { name: 'Add spool' }))
    expect(await within(form).findByLabelText('Colour')).toHaveAccessibleDescription('This field may not be blank.')
    expect(within(form).getByLabelText('Cost per kg (₹)')).toHaveAttribute('aria-invalid', 'true')
  })
})
