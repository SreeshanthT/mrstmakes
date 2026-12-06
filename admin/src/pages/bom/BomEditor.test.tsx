import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Bom, Component, ComponentBomLine, FrameSize, LithophaneSize, PrintedBomLine } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const A5: LithophaneSize = {
  id: 1, name: '15 x 20 cm', width_mm: '150.0', height_mm: '200.0', orientation: 'portrait',
  min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '',
  product: 7, product_sku: 'LITHO-A5', active: true, sort_order: 2, components_cost: '24.00',
}
const LED: Component = { id: 11, name: 'LED strip', unit: 'm', unit_cost: '40.00', notes: '', active: true }
const USB: Component = { id: 12, name: 'USB-C port', unit: 'pc', unit_cost: '12.00', notes: '', active: true }

const line = (over: Partial<ComponentBomLine>): ComponentBomLine => ({
  id: 1, kind: 'component', component: 11, component_name: 'LED strip', unit: 'm', component_active: true,
  qty: '0.600', sort_order: 1, unit_cost: '40.00', line_cost: '24.00', ...over,
})

describe('bill of materials on a size', () => {
  it('adds a component, changes a quantity and removes a line, with the total', async () => {
    let bom: Bom = { lines: [line({})], components_cost: '24.00' }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /lithophane-sizes/': () => ({ body: page([{ ...A5, components_cost: bom.components_cost }]) }),
      'GET /products/': { body: page([]) },
      'GET /lithophane-sizes/1/bom/': () => ({ body: bom }),
      'GET /components/?active=true': { body: page([LED, USB]) },
      'POST /lithophane-sizes/1/bom/': (c: Call) => {
        const body = c.body as { component: number; qty: string }
        bom = { lines: [...bom.lines, line({ id: 2, component: body.component, component_name: 'USB-C port', unit: 'pc',
          qty: '2.000', line_cost: '24.00' })], components_cost: '48.00' }
        return { status: 201, body: bom }
      },
      'PATCH /lithophane-sizes/1/bom/1/': () => {
        bom = { lines: [line({ qty: '1.000', line_cost: '40.00' }), bom.lines[1]], components_cost: '64.00' }
        return { body: bom }
      },
      'DELETE /lithophane-sizes/1/bom/2/': () => {
        bom = { lines: [bom.lines[0]], components_cost: '40.00' }
        return { body: bom }
      },
    })
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const section = await screen.findByRole('region', { name: 'What goes with it' })
    expect(await within(section).findByRole('cell', { name: 'LED strip' })).toBeInTheDocument()
    expect(within(section).getByRole('row', { name: /Components cost/ })).toHaveTextContent('₹24.00')
    // only components not on the list are offered
    const picker = within(section).getByLabelText('Component')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Choose…', 'USB-C port (₹12.00 per piece)',
    ])
    await user.selectOptions(picker, '12')
    await user.clear(within(section).getByLabelText('Quantity'))
    await user.type(within(section).getByLabelText('Quantity'), '2')
    await user.click(within(section).getByRole('button', { name: 'Add to the list' }))
    expect(await within(section).findByRole('cell', { name: 'USB-C port' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ component: 12, qty: '2' })
    expect(within(section).getByRole('row', { name: /Components cost/ })).toHaveTextContent('₹48.00')

    const qty = within(section).getByLabelText('Quantity of LED strip')
    await user.clear(qty)
    await user.type(qty, '1')
    await user.click(within(section).getByRole('button', { name: 'Save quantity of LED strip' }))
    await waitFor(() => expect(within(section).getByRole('row', { name: /Components cost/ })).toHaveTextContent('₹64.00'))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ qty: '1' })

    await user.click(within(section).getByRole('button', { name: 'Remove USB-C port' }))
    await waitFor(() => expect(within(section).queryByRole('cell', { name: 'USB-C port' })).not.toBeInTheDocument())
    expect(within(section).getByRole('row', { name: /Components cost/ })).toHaveTextContent('₹40.00')
    // the list's parts cost follows the changes
    await waitFor(() => expect(screen.getByRole('table', { name: 'Lithophane sizes' })).toHaveTextContent('₹40.00'))
  })

  it('shows an API error from adding', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /lithophane-sizes/': { body: page([A5]) },
      'GET /products/': { body: page([]) },
      'GET /lithophane-sizes/1/bom/': { body: { lines: [], components_cost: '0.00' } },
      'GET /components/?active=true': { body: page([LED]) },
      'POST /lithophane-sizes/1/bom/': apiError(400, 'validation_error', 'Some inputs are not valid',
        { qty: ['A quantity above 0, with at most 3 decimal places.'] }),
    })
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const section = await screen.findByRole('region', { name: 'What goes with it' })
    expect(await within(section).findByText('Nothing yet.')).toBeInTheDocument()
    await user.selectOptions(within(section).getByLabelText('Component'), '11')
    await user.click(within(section).getByRole('button', { name: 'Add to the list' }))
    expect(await within(section).findByText('A quantity above 0, with at most 3 decimal places.')).toBeInTheDocument()
  })
})

const printed = (over: Partial<PrintedBomLine>): PrintedBomLine => ({
  id: 5, kind: 'printed', name: 'Front frame', source: 'typed', grams: '50.00', minutes: 120, has_file: false,
  sort_order: 2, filament_cost_per_kg: null, line_cost: '58.60', ...over,
})

describe('printed parts', () => {
  const routes = (extra: Record<string, unknown>) => ({
    'GET /me/': { body: OWNER },
    'GET /lithophane-sizes/': { body: page([A5]) },
    'GET /products/': { body: page([]) },
    'GET /components/?active=true': { body: page([LED]) },
    ...extra,
  })

  async function open(user: ReturnType<typeof renderApp>['user']) {
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    return screen.findByRole('region', { name: 'What goes with it' })
  }

  it('adds a typed part and shows the printed and total costs', async () => {
    let bom: Bom = { lines: [line({})], components_cost: '24.00', printed_cost: '0.00', total_cost: '24.00', cost_problem: null }
    const { calls } = mockApi(routes({
      'GET /lithophane-sizes/1/bom/': () => ({ body: bom }),
      'POST /lithophane-sizes/1/bom/': () => {
        bom = { ...bom, lines: [...bom.lines, printed({ filament_cost_per_kg: '1200.00', line_cost: '73.60' })],
          printed_cost: '73.60', total_cost: '97.60' }
        return { status: 201, body: bom }
      },
      'PATCH /lithophane-sizes/1/bom/5/': () => {
        bom = { ...bom, lines: [bom.lines[0], printed({ grams: '40.00', filament_cost_per_kg: '1200.00', line_cost: '61.60' })], printed_cost: '61.60',
          total_cost: '85.60' }
        return { body: bom }
      },
    }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    const section = await open(user)
    const form = within(section).getByRole('form', { name: 'Add a printed part' })
    const add = within(form).getByRole('button', { name: 'Add printed part' })
    expect(add).toBeDisabled()
    await user.type(within(form).getByLabelText('Printed part'), ' Front frame ')
    await user.type(within(form).getByLabelText('Grams'), '50')
    await user.type(within(form).getByLabelText('Minutes'), '120')
    await user.type(within(form).getByLabelText('Filament ₹ per kg'), '1200')
    await user.click(add)
    expect(await within(section).findByLabelText('Grams of Front frame')).toHaveValue('50.00')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      kind: 'printed', name: 'Front frame', source: 'typed', grams: '50', minutes: '120', filament_cost_per_kg: '1200',
    })
    expect(within(section).getByRole('row', { name: /Printed parts cost/ })).toHaveTextContent('₹73.60')
    expect(within(section).getByRole('row', { name: /^Total/ })).toHaveTextContent('₹97.60')
    expect(within(form).getByLabelText('Printed part')).toHaveValue('')

    const grams = within(section).getByLabelText('Grams of Front frame')
    await user.clear(grams)
    await user.type(grams, '40')
    await user.click(within(section).getByRole('button', { name: 'Save changes to Front frame' }))
    await waitFor(() => expect(within(section).getByRole('row', { name: /^Total/ })).toHaveTextContent('₹85.60'))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ grams: '40', minutes: '120' })

    // clearing the filament price goes back to the default; only what changed is sent
    await user.clear(within(section).getByLabelText('Filament ₹ per kg of Front frame'))
    await user.click(within(section).getByRole('button', { name: 'Save changes to Front frame' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2))
    expect(calls.filter((c) => c.method === 'PATCH')[1].body).toEqual({ filament_cost_per_kg: null })
  })

  it('adds a part from a sliced file: add, link, PUT, confirm', async () => {
    let bom: Bom = { lines: [], components_cost: '0.00', printed_cost: '0.00', total_cost: '0.00', cost_problem: null }
    const waiting = printed({ source: 'file', grams: null, minutes: null, line_cost: null })
    const { calls } = mockApi(routes({
      'GET /lithophane-sizes/1/bom/': () => ({ body: bom }),
      'POST /lithophane-sizes/1/bom/': () => {
        bom = { ...bom, lines: [waiting] }
        return { status: 201, body: bom }
      },
      'POST /lithophane-sizes/1/bom/5/file/': { body: { upload_url: '/media/catalog/bom/5/new.3mf?token=p' } },
      'PUT /media/catalog/bom/5/new.3mf': { status: 200 },
      'POST /lithophane-sizes/1/bom/5/file/confirm/': () => {
        bom = { ...bom, lines: [printed({ source: 'file', has_file: true })], printed_cost: '58.60', total_cost: '58.60' }
        return { body: bom }
      },
    }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    const section = await open(user)
    const form = within(section).getByRole('form', { name: 'Add a printed part' })
    await user.type(within(form).getByLabelText('Printed part'), 'Front frame')
    await user.click(within(form).getByLabelText('Upload a sliced .3mf'))
    expect(within(form).queryByLabelText('Grams')).not.toBeInTheDocument()
    await user.upload(within(form).getByLabelText('Sliced file'), new File(['PK'], 'frame.3mf'))
    await user.click(within(form).getByRole('button', { name: 'Add printed part' }))
    expect(await within(section).findByText('from the sliced file')).toBeInTheDocument()
    expect(within(section).getByLabelText('Grams of Front frame')).toHaveValue('50.00')
    expect(within(section).getByText(/Replace file/)).toBeInTheDocument()
    const order = calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`)
    expect(order).toEqual(['POST /lithophane-sizes/1/bom/', 'POST /lithophane-sizes/1/bom/5/file/',
      'PUT /media/catalog/bom/5/new.3mf', 'POST /lithophane-sizes/1/bom/5/file/confirm/'])
    expect(calls.find((c) => c.method === 'POST' && c.path === '/lithophane-sizes/1/bom/')!.body).toEqual({ kind: 'printed', name: 'Front frame', source: 'file' })
    expect(calls.find((c) => c.path === '/lithophane-sizes/1/bom/5/file/')!.body)
      .toEqual({ content_type: 'application/octet-stream' })
  })

  it('does not upload a chosen file when the part is typed', async () => {
    let bom: Bom = { lines: [], components_cost: '0.00', printed_cost: '0.00', total_cost: '0.00', cost_problem: null }
    const { calls } = mockApi(routes({
      'GET /lithophane-sizes/1/bom/': () => ({ body: bom }),
      'POST /lithophane-sizes/1/bom/': () => {
        bom = { ...bom, lines: [printed({})] }
        return { status: 201, body: bom }
      },
    }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    const section = await open(user)
    const form = within(section).getByRole('form', { name: 'Add a printed part' })
    await user.type(within(form).getByLabelText('Printed part'), 'Front  frame')
    await user.click(within(form).getByLabelText('Upload a sliced .3mf'))
    await user.upload(within(form).getByLabelText('Sliced file'), new File(['PK'], 'frame.3mf'))
    await user.click(within(form).getByLabelText('Type the numbers'))
    await user.type(within(form).getByLabelText('Grams'), '50')
    await user.type(within(form).getByLabelText('Minutes'), '120')
    await user.click(within(form).getByRole('button', { name: 'Add printed part' }))
    expect(await within(section).findByLabelText('Grams of Front frame')).toHaveValue('50.00')
    expect(calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`))
      .toEqual(['POST /lithophane-sizes/1/bom/'])
  })

  it('shows a refused file and why a part cannot be costed', async () => {
    mockApi(routes({
      'GET /lithophane-sizes/1/bom/': { body: { lines: [printed({ line_cost: null })], components_cost: '0.00',
        printed_cost: null, total_cost: null, cost_problem: 'Choose the printer that prices store quotes in Settings' } },
      'POST /lithophane-sizes/1/bom/5/file/': { body: { upload_url: '/media/catalog/bom/5/new.3mf?token=p' } },
      'PUT /media/catalog/bom/5/new.3mf': { status: 200 },
      'POST /lithophane-sizes/1/bom/5/file/confirm/': apiError(400, 'no_estimate', 'This file has no slicer estimate.'),
    }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    const section = await open(user)
    expect(await within(section).findByRole('note')).toHaveTextContent('Choose the printer that prices store quotes')
    expect(within(section).getByRole('row', { name: /Printed parts cost/ })).toHaveTextContent('—')
    await user.upload(within(section).getByLabelText(/Upload .3mf for Front frame/), new File(['x'], 'frame.3mf'))
    expect(await within(section).findByText('This file has no slicer estimate.')).toBeInTheDocument()
  })
})

describe('bill of materials on a frame', () => {
  it('lets Production edit the frame list without seeing costs', async () => {
    const SMALL = {
      id: 2, name: 'Small', style: 'honeycomb', stand_portrait: null, stand_landscape: null, stands: [], offer_problem: null, shape: 'rect', art_width_mm: '120.0', art_height_mm: '150.0', frame_width_mm: '12.0',
      allow_portrait: true, allow_landscape: true, addon_name: '', product: 5,
      product_sku: 'HONEYCOMB', process_profile: null, filament_profile: null, white_filament_profile: null,
      active: true, sort_order: 1, orientations: [], problem: null, components_cost: null,
    } as unknown as FrameSize
    const { unit_cost: _a, line_cost: _b, ...noCost } = line({ component: 20, component_name: 'Wall hook', unit: 'pc', qty: '1.000' })
    void _a
    void _b
    mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /honeycomb/frame-sizes/': { body: page([SMALL]) },
      'GET /products/': { body: page([]) },
      'GET /honeycomb/frame-sizes/2/bom/': { body: { lines: [noCost] } },
      'GET /components/?active=true': { body: page([{ ...LED, unit_cost: undefined }]) },
    })
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /Edit.*Small/ }))
    const section = await screen.findByRole('region', { name: 'What goes with it' })
    expect(await within(section).findByLabelText('Quantity of Wall hook')).toHaveValue('1.000')
    expect(within(section).queryByText(/Components cost/)).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Parts cost' })).not.toBeInTheDocument()
    expect(within(within(section).getByLabelText('Component')).getByRole('option', { name: 'LED strip' }))
      .toBeInTheDocument()
  })
})
