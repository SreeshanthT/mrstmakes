import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Printer } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const A1: Printer = {
  id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'busy', avg_watts: 100,
  active: true, purchase_cost: '30000.00', resale_value: '6000.00', parts_budget: '6000.00', life_hours: 5000,
}
const A1_NO_COSTS: Printer = {
  id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'busy', avg_watts: 100, active: true,
}

describe('printers page', () => {
  it('shows the Owner the wear columns', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /printers/': { body: page([A1]) } })
    renderApp('/printers', { token: 't' })
    const row = (await screen.findByText('A1-01', { selector: 'strong' })).closest('tr')!
    expect(within(row).getByText('busy')).toBeInTheDocument()
    expect(within(row).getByText('₹30,000.00')).toBeInTheDocument()
    expect(within(row).getByText('₹6.00')).toBeInTheDocument() // (30,000 + 6,000 - 6,000) / 5,000 h
    expect(screen.getByRole('button', { name: 'Add printer' })).toBeInTheDocument()
  })

  it('shows Production the list without costs or edit buttons', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /printers/': { body: page([A1_NO_COSTS]) } })
    renderApp('/printers', { token: 't' })
    await screen.findByText('A1-01', { selector: 'strong' })
    expect(screen.queryByText('Wear / hour')).not.toBeInTheDocument()
    expect(screen.queryByText('Purchase cost')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add printer' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Edit/ })).not.toBeInTheDocument()
    expect(screen.getByText('Printers are added and edited by the Owner.')).toBeInTheDocument()
  })

  it('adds a printer and reloads the list', async () => {
    let printers = [A1]
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': () => ({ body: page(printers) }),
      'POST /printers/': (call) => {
        const created = { ...A1, ...(call.body as object), id: 2, status: 'free' } as Printer
        printers = [...printers, created]
        return { status: 201, body: created }
      },
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add printer' }))
    const form = screen.getByRole('region', { name: 'Add printer' })
    await user.type(within(form).getByLabelText('Code'), 'A1-02')
    await user.type(within(form).getByLabelText('Name'), 'Second A1')
    await user.clear(within(form).getByLabelText('Purchase cost (₹)'))
    await user.type(within(form).getByLabelText('Purchase cost (₹)'), '30000')
    expect(within(form).getByText('₹6.00/h')).toBeInTheDocument() // 30,000 / 5,000 default hours
    await user.click(within(form).getByRole('button', { name: 'Add printer' }))

    expect(await screen.findByText('A1-02', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Add printer' })).not.toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.body).toMatchObject({
      code: 'A1-02', name: 'Second A1', avg_watts: 100, purchase_cost: '30000', life_hours: 5000, active: true,
    })
  })

  it('shows API field errors on the inputs', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page([A1]) },
      'POST /printers/': apiError(400, 'validation_error', 'Some inputs are not valid', {
        resale_value: ['Resale value cannot be more than the purchase cost plus the parts budget.'],
        life_hours: ['Ensure this value is greater than or equal to 1.'],
      }),
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add printer' }))
    const form = screen.getByRole('region', { name: 'Add printer' })
    await user.click(within(form).getByRole('button', { name: 'Add printer' }))
    expect(await within(form).findByLabelText('Resale value (₹)')).toHaveAccessibleDescription(
      /cannot be more than the purchase cost/,
    )
    expect(within(form).getByLabelText('Life in print hours')).toHaveAttribute('aria-invalid', 'true')
    expect(within(form).queryByRole('alert')).not.toBeInTheDocument() // every message sits on its input
  })

  it('edits a printer with PATCH and reloads the list', async () => {
    let printers = [A1]
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': () => ({ body: page(printers) }),
      'PATCH /printers/1/': (call) => {
        printers = [{ ...A1, ...(call.body as object) } as Printer]
        return { body: printers[0] }
      },
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit A1-01' }))
    const form = screen.getByRole('region', { name: 'Edit printer A1-01' })
    const life = within(form).getByLabelText('Life in print hours')
    await user.clear(life)
    await user.type(life, '6000')
    await user.click(within(form).getByRole('button', { name: 'Save printer' }))
    await screen.findByRole('button', { name: 'Add printer' }) // form closed
    expect(await screen.findByText('₹5.00')).toBeInTheDocument() // 30,000 / 6,000 h after the reload
    expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ life_hours: 6000, code: 'A1-01' })
  })
})
