import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { HoneycombUnit, HoneycombUnitDetail } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

/** Packing (roles.py): orders and shipping, and reading honeycomb units. */
const PACKING = {
  id: 4, username: 'packer', role: 'Packing',
  permissions: ['catalog.view_product', 'sales.view_salesorder', 'fulfilment.view_shipment', 'honeycomb.view_honeycombunit'],
}

const ROW: HoneycombUnit = {
  id: 1, unit_code: 'HC-0001', status: 'built', legacy_number: null,
  order: { id: 10, order_no: 'MST-10001', status: 'in_production' },
  frame: { name: 'Large', shape: 'rect', orient: 'portrait', outer_mm: [252, 309] },
  thumb_url: '/media/honeycomb/HC-0001/client-preview.png?token=a', photo_deleted_at: null,
  created_at: '2026-12-04T10:00:00Z',
}
const OLD: HoneycombUnit = {
  ...ROW, id: 2, unit_code: 'HC-0002', status: 'done', legacy_number: 'HC-0042', thumb_url: null,
}
const DETAIL: HoneycombUnitDetail = {
  ...ROW,
  settings: { orient: 'portrait', detail: 3, brightness: 0.12 },
  frame_spec: {},
  build_stats: {
    cells: 800, keyholes: 2, keyhole_spacing_mm: 160,
    parts: {
      'HC-0001_panel_top.stl': { watertight: true, volume_cm3: 40.1, grams_pla: 50, bbox_mm: [252.2, 160.4, 2.5] },
      'HC-0001_panel_bottom.stl': { watertight: true, volume_cm3: 38, grams_pla: 47, bbox_mm: [252, 150, 2.5] },
    },
  },
  slice_profiles: [{ kind: 'process', name: 'Honeycomb', number: 1 }],
  files: {
    photo: '/media/p.jpg?token=1', prepared: '/media/prep.png?token=1', client_preview: '/media/cp.png?token=1',
    final_preview: null, zip: '/media/z.zip?token=1',
    sliced: [{ part: 'HC-0001_panel_top.stl', url: '/media/top.gcode.3mf?token=1' }],
  },
}

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /honeycomb/units/': { body: page([ROW, OLD]) },
    'GET /honeycomb/units/1/': { body: DETAIL },
    ...extra,
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('honeycomb units', () => {
  it('lists the units with thumbnails, old numbers and status tabs', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/honeycomb', { token: 't' })
    const first = (await screen.findByRole('link', { name: 'HC-0001' })).closest('tr')!
    expect(within(first).getByRole('img', { name: 'Preview of HC-0001' })).toHaveAttribute('src', ROW.thumb_url)
    expect(within(first).getByRole('link', { name: 'MST-10001' })).toHaveAttribute('href', '/orders/10')
    expect(within(first).getByText('Large, portrait')).toBeInTheDocument()
    const old = screen.getByRole('link', { name: 'HC-0002' }).closest('tr')!
    expect(within(old).getByText('(HC-0042)')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Printing' }))
    await vi.waitFor(() => expect(calls.some((c) => c.query.get('status') === 'printing')).toBe(true))
  })

  it('shows a unit with its pictures, settings, parts and downloads', async () => {
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    mockApi(routes(OWNER))
    const { user } = renderApp('/honeycomb/1', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'HC-0001' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Photo' })).toHaveAttribute('src', DETAIL.files.photo)
    expect(screen.getByRole('img', { name: 'Customer preview' })).toHaveAttribute('src', DETAIL.files.client_preview)
    expect(within(screen.getByRole('region', { name: 'Print preview' })).getByText('No print preview.'))
      .toBeInTheDocument()
    const settings = screen.getByRole('region', { name: 'Settings' })
    expect(within(settings).getByText('Detail')).toBeInTheDocument()
    const files = screen.getByRole('region', { name: 'Print files' })
    const top = within(files).getByText('HC-0001_panel_top.stl').closest('tr')!
    expect(within(top).getByText('252 × 160 × 3')).toBeInTheDocument()
    expect(within(top).getByText('50 g')).toBeInTheDocument()
    expect(within(files).getByText('Two keyholes, hang on two screws 160 mm apart.')).toBeInTheDocument()
    expect(within(files).getByText('Sliced with Honeycomb v1.')).toBeInTheDocument()
    await user.click(within(files).getByRole('button', { name: 'Download sliced HC-0001_panel_top (.3mf)' }))
    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('/media/top.gcode.3mf?token=1'))
  })

  it('shows a desk piece with its stand instead of keyholes', async () => {
    const desk = { ...DETAIL, build_stats: { ...DETAIL.build_stats, keyholes: 0, keyhole_spacing_mm: null,
      stand_mm: [130.0, 60.0] as [number, number] } }
    mockApi(routes(OWNER, { 'GET /honeycomb/units/1/': { body: desk } }))
    renderApp('/honeycomb/1', { token: 't' })
    const files = await screen.findByRole('region', { name: 'Print files' })
    expect(within(files).getByText('Desk piece: stands in its printed stand (130 × 60 mm), no keyholes.'))
      .toBeInTheDocument()
    expect(within(files).queryByText(/keyholes, hang/)).not.toBeInTheDocument()
  })

  it('moves a unit through printing to done', async () => {
    let unit: HoneycombUnitDetail = DETAIL
    const { calls } = mockApi(
      routes(PRODUCTION, {
        'POST /honeycomb/units/1/status/': (call: { body: unknown }) => {
          unit = { ...unit, status: (call.body as { status: HoneycombUnit['status'] }).status }
          return { body: unit }
        },
      }),
    )
    const { user } = renderApp('/honeycomb/1', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Start printing' }))
    expect(await screen.findByRole('button', { name: 'Mark done' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back to ready to print' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rebuild STL' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Mark done' }))
    await screen.findByText('done')
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { status: 'printing' }, { status: 'done' },
    ])
    expect(screen.queryByRole('button', { name: 'Mark done' })).not.toBeInTheDocument()
  })

  it('sends a piece on a planned plate to its batch instead of moving it by hand', async () => {
    mockApi(
      routes(PRODUCTION, {
        'GET /honeycomb/units/1/': { body: { ...DETAIL, batch: { id: 5, batch_no: 'MSM-20261210-01', status: 'planned' } } },
      }),
    )
    renderApp('/honeycomb/1', { token: 't' })
    expect(await screen.findByRole('link', { name: 'MSM-20261210-01' })).toHaveAttribute('href', '/batches/5')
    expect(screen.getByText('This piece moves with its batches: start and finish it there.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Rebuild STL' })).toBeInTheDocument() // nothing printed yet
    expect(screen.queryByRole('button', { name: 'Start printing' })).not.toBeInTheDocument()
  })

  it('rebuilds and waits for the new parts', async () => {
    let unit: HoneycombUnitDetail = DETAIL
    mockApi(
      routes(OWNER, {
        'GET /honeycomb/units/1/': () => ({ body: unit }),
        'POST /honeycomb/units/1/rebuild/': () => {
          const queued = unit
          // the same figures as before: only the worker's time stamp tells the build is in
          unit = {
            ...unit, build_stats: { ...unit.build_stats, built_at: '2026-12-04T11:00:00Z' }, slice_profiles: [],
            files: { ...unit.files, final_preview: '/media/fp.png?token=2', sliced: [] },
          }
          return { status: 202, body: queued }
        },
      }),
    )
    const { user } = renderApp('/honeycomb/1', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Rebuild STL' }))
    expect(await screen.findByText('Rebuilt: the new parts are ready.', {}, { timeout: 6000 })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'Print preview' })).toHaveAttribute('src', '/media/fp.png?token=2')
    expect(screen.queryByText(/Download sliced/)).not.toBeInTheDocument()
  })

  it('stops waiting when the worker leaves the piece alone (moved to printing meanwhile)', async () => {
    let unit: HoneycombUnitDetail = DETAIL
    mockApi(
      routes(OWNER, {
        'GET /honeycomb/units/1/': () => ({ body: unit }),
        'POST /honeycomb/units/1/rebuild/': () => {
          const queued = unit
          unit = { ...unit, status: 'printing' }
          return { status: 202, body: queued }
        },
      }),
    )
    const { user } = renderApp('/honeycomb/1', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Rebuild STL' }))
    expect(await screen.findByText('The rebuild was not used: the piece changed meanwhile.', {}, { timeout: 6000 }))
      .toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Mark done' })).toBeEnabled()
  })

  it('says why a rebuild is refused', async () => {
    mockApi(
      routes(OWNER, {
        'POST /honeycomb/units/1/rebuild/': apiError(409, 'photo_deleted', "This unit's photo is no longer kept"),
      }),
    )
    const { user } = renderApp('/honeycomb/1', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Rebuild STL' }))
    expect(await screen.findByText(/no longer kept/)).toBeInTheDocument()
  })

  it('shows a purged unit without its files', async () => {
    mockApi(routes(OWNER, {
      'GET /honeycomb/units/1/': {
        body: {
          ...DETAIL, status: 'done', photo_deleted_at: '2026-12-01T00:00:00Z',
          files: { photo: null, prepared: null, client_preview: null, final_preview: null, zip: null, sliced: [] },
        },
      },
    }))
    renderApp('/honeycomb/1', { token: 't' })
    expect(await screen.findByText(/^Deleted on/)).toBeInTheDocument()
    expect(screen.getByText('The print files were deleted with the photo.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rebuild STL' })).not.toBeInTheDocument()
  })

  it('lets Packing look but not act', async () => {
    mockApi(routes(PACKING))
    renderApp('/honeycomb/1', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'HC-0001' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start printing' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Rebuild STL' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Honeycomb' }))
      .toBeInTheDocument()
  })
})
