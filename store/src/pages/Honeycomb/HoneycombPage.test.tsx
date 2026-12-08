import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { Frame, HcQuote, HoneycombOptions } from '../../api/honeycomb'
import type { EngineNumbers, Prepared, Spec } from '../../../../web-shared/honeycomb/cells'
import { loadPrepared } from '../../honeycomb/loadPrepared'
import { savedHoneycombQuote } from '../../honeycomb/session'
import { apiError, mockApi } from '../../test/api'
import { POLL_MS } from './PhotoUpload'
import { ESTIMATE_DEBOUNCE_MS } from './HoneycombPage'

// a small prepared photo: a round subject in the middle, mid-grey
function prepared(): Prepared {
  const w = 60
  const h = 75
  const L = new Float32Array(w * h).fill(0.4)
  const A = new Uint8Array(w * h)
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) A[y * w + x] = (x - 30) ** 2 + (y - 35) ** 2 < 500 ? 1 : 0
  return { w, h, L, A }
}

vi.mock('../../honeycomb/loadPrepared', () => ({
  loadPrepared: vi.fn(async () => prepared()),
  canvasPng: vi.fn(async () => null),
}))

const fixture = JSON.parse(readFileSync(resolve(__dirname, '../../../../backend/apps/honeycomb/tests/fixtures/cells.json'),
  'utf-8')) as { engine: EngineNumbers; cases: { name: string; spec: Spec }[] }
const specOf = (name: string) => fixture.cases.find((c) => c.name === name)!.spec
const ENGINE: EngineNumbers = {
  ...fixture.engine,
  defaults: { orient: 'portrait', detail: 4, brightness: 0.12, contrast: 1.5, zoom: 1, panx: 0, pany: -0.2 },
  limits: { detail: [1, 5], brightness: [-0.4, 0.4], contrast: [0.8, 2.2], zoom: [1, 2.5], panx: [-1, 1], pany: [-1, 1] },
  lattice_t: 2.5,
  frame_t: 6,
}
/** An orientation with exactly the fields GET /store/honeycomb/options/ sends (services.orientations), no more:
 * the fixture spec has extra keys, and a field the API left out once blanked the page in the real store. */
const orient = (spec: Spec, o: 'portrait' | 'landscape') => ({
  orient: o, outer_mm: spec.outer, panels: spec.panels, split: spec.split, origin: spec.origin,
  art_poly: spec.art_poly, outer_poly: spec.outer_poly, art: spec.art, outer: spec.outer,
})
const SMALL: Frame = {
  id: 1, name: 'Small', shape: 'rect', addon_name: '', from_price: '1499.00',
  orientations: [orient(specOf('rect portrait detail 1'), 'portrait'), orient(specOf('rect landscape zoom and pan'), 'landscape')],
}
const CIRCLE: Frame = {
  id: 5, name: 'Medium', shape: 'circle', addon_name: '', from_price: '2199.00',
  orientations: [orient(specOf('circle'), 'portrait')],
}
const OPTIONS: HoneycombOptions = { frames: [SMALL, CIRCLE], engine: ENGINE, eta_days: 7, currency: 'INR' }
const TOKEN = '7a1d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const Q = `/store/honeycomb/quotes/${TOKEN}`
const quote = (over: Partial<HcQuote> = {}): HcQuote => ({
  token: TOKEN, status: 'preparing', expires_at: '2026-12-06T10:00:00Z', prepared_url: null, frame: null, settings: null,
  est_price: null, final_price: null, needs_acceptance: false, message: '', ...over,
})
const READY = quote({ status: 'ready', prepared_url: '/media/prepared.png' })

/** The quote's answers to GET, one after another (the last one repeats); `next()` swaps them mid-test. */
function polls(first: (HcQuote | 'error')[]) {
  let list = first
  let n = 0
  return {
    reply: () => {
      const item = list[Math.min(n++, list.length - 1)]
      return item === 'error' ? { status: 503, body: { error: { code: 'down', message: 'Down', fields: {} } } }
        : { body: item }
    },
    next: (more: (HcQuote | 'error')[]) => {
      list = more
      n = 0
    },
  }
}

function routes(get: ReturnType<typeof polls>, extra: Record<string, unknown> = {}) {
  return {
    'GET /store/honeycomb/options/': { body: OPTIONS },
    'POST /store/honeycomb/quotes/': {
      status: 201, body: { token: TOKEN, photo_upload_url: '/upload/photo', expires_at: '2026-12-06T10:00:00Z' },
    },
    'PUT /upload/photo': { body: {} },
    [`POST ${Q}/submit/`]: { status: 202, body: { token: TOKEN, status: 'preparing' } },
    [`GET ${Q}/`]: get.reply,
    'POST /store/honeycomb/estimate/': { body: { price: '1899.00', eta_days: 7, currency: 'INR' } },
    [`POST ${Q}/price/`]: {
      status: 202, body: { ...quote({ status: 'pricing', est_price: '1899.00' }), preview_upload_url: '/upload/preview' },
    },
    ...extra,
  } as Parameters<typeof mockApi>[0]
}

beforeEach(() => {
  window.sessionStorage.clear()
  window.history.pushState({}, '', '/photo/honeycomb/honeycomb')
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.mocked(loadPrepared).mockImplementation(async () => prepared())
})
afterEach(() => vi.useRealTimers())

const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

async function choosePhoto() {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  render(<App />)
  await screen.findByText('Choose photo')
  await user.click(screen.getByRole('checkbox'))
  await user.upload(screen.getByLabelText(/Choose photo/), new File(['jpeg'], 'me.jpg', { type: 'image/jpeg' }))
  return user
}

/** Consent, a photo, the cut-out polled to ready: the designer shows. */
async function design() {
  const user = await choosePhoto()
  await tick(POLL_MS * 2 + 50)
  await screen.findByLabelText('Preview of your honeycomb wall art')
  return user
}

describe('honeycomb page', () => {
  it('lists the three products, opens one, and its photo picker waits for consent', async () => {
    window.history.pushState({}, '', '/honeycomb')
    const { calls } = mockApi(routes(polls([quote()]), {
      'GET /store/honeycomb/options/?style=line': { body: { ...OPTIONS, frames: [] } },
    }))
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    // an old /honeycomb link lands on the honeycomb products of Your photo (#301, #328)
    expect(window.location.pathname).toBe('/photo/honeycomb')
    const menu = screen.getByRole('navigation', { name: 'Shop' })
    expect(within(menu).getByRole('link', { name: 'Your photo' })).toHaveAttribute('aria-current', 'page')
    const tabs = screen.getByRole('navigation', { name: 'Made from your photo' })
    expect(within(tabs).getByRole('link', { name: 'Honeycomb portrait' })).toHaveAttribute('aria-current', 'page')
    expect(within(tabs).getByRole('link', { name: 'Lithophane' })).toHaveAttribute('href', '/photo/lithophane')
    const products = screen.getByRole('list', { name: 'Honeycomb portraits' })
    const links = within(products).getAllByRole('link')
    expect(links.map((a) => a.getAttribute('href'))).toEqual(
      ['/photo/honeycomb/duo', '/photo/honeycomb/honeycomb', '/photo/honeycomb/line'])
    expect(await within(links[1]).findByText('from ₹1,499')).toBeInTheDocument() // its cheapest frame
    expect(await within(links[2]).findByText('Coming soon')).toBeInTheDocument() // no frame on offer
    expect([...new Set(calls.filter((c) => c.path === '/store/honeycomb/options/').map((c) => c.query))].sort())
      .toEqual(['style=duo', 'style=honeycomb', 'style=line'])
    await user.click(within(links[1]).getByText('Honeycomb (all black)'))
    expect(window.location.pathname).toBe('/photo/honeycomb/honeycomb')
    expect(await screen.findByRole('heading', { name: 'Honeycomb (all black)', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Or pick a ready-made design' }))
      .toHaveAttribute('href', '/designs/honeycomb?style=honeycomb')
    await screen.findByText('Choose photo')
    expect(screen.getByText(/Shown on a white wall/)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'How it is made' })).toHaveTextContent('Wall or desk')
    // as in the old studio: the picker is there at once, but a photo without the tick is refused
    await userEvent.upload(screen.getByLabelText(/Choose photo/), new File(['jpeg'], 'me.jpg', { type: 'image/jpeg' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Please tick the box')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    // cards 2 and 3 wait, dimmed, for the photo
    expect(screen.getByRole('region', { name: 'Make it yours' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('uploads, waits for the cut-out, shows a live estimate and gets an accepted final price', async () => {
    const get = polls([quote(), READY])
    const { calls } = mockApi(routes(get, {
      [`POST ${Q}/accept/`]: { body: quote({ status: 'priced', final_price: '2499.00', needs_acceptance: false }) },
    }))
    const user = await design()
    expect(savedHoneycombQuote()).toBe(TOKEN)
    expect(calls.find((c) => c.path === '/store/honeycomb/quotes/')!.body).toMatchObject({
      photo_content_type: 'image/jpeg', consent: true, turnstile_token: 'test-pass',
    })
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    expect(await screen.findByText('₹1,899')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/store/honeycomb/estimate/').at(-1)!.body).toMatchObject({
      frame: 1, orient: 'portrait', style: 'honeycomb',
    })
    // the stand is optional now (#340): the piece line no longer says it stands on one
    expect(screen.getByText(/\d cells/)).not.toHaveTextContent('desk stand')
    get.next([READY, quote({ status: 'pricing' }), quote({ status: 'priced', final_price: '2499.00', needs_acceptance: true })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    expect(await screen.findByText(/Working out the exact print time/)).toBeInTheDocument()
    expect(screen.getByRole('slider', { name: 'Detail' })).toBeDisabled() // locked while pricing
    await tick(POLL_MS * 2 + 50)
    const accept = await screen.findByRole('button', { name: 'Accept ₹2,499' })
    expect(calls.find((c) => c.path === `${Q}/price/`)!.body).toMatchObject({
      frame: 1, settings: { orient: 'portrait', detail: 4, style: 'honeycomb' },
    })
    await user.click(accept)
    // accepted: the shop's own checkout takes the honeycomb quote's token
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    // a change after pricing needs a new final price
    fireEvent.change(screen.getByRole('slider', { name: 'Detail' }), { target: { value: '3' } })
    expect(await screen.findByRole('button', { name: 'Get the final price' })).toBeInTheDocument()
  })

  it('offers the desk stand in stock and adds the piece and the stand to the cart together (#340)', async () => {
    const get = polls([quote(), READY])
    const stand = { sku: 'STAND-1-P', name: 'Desk stand – Small', price: '249.00', image_url: null }
    const { calls } = mockApi(routes(get, {
      'GET /store/honeycomb/options/': { body: { ...OPTIONS, frames: [{ ...SMALL, stands: { portrait: stand, landscape: null } }, CIRCLE] } },
      [`POST ${Q}/accept/`]: { body: quote({ status: 'priced', final_price: '2499.00', needs_acceptance: false }) },
      'POST /store/cart/': { status: 201, body: { lines: [], total: '0', can_checkout: false } },
    }))
    const user = await design()
    const card = screen.getByRole('group', { name: 'Goes well with' })
    expect(card).toHaveTextContent('₹249')
    get.next([READY, quote({ status: 'priced', final_price: '2499.00', needs_acceptance: true })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    await tick(POLL_MS * 2 + 50)
    await user.click(await screen.findByRole('button', { name: 'Accept ₹2,499' }))
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()  // without the stand: as before
    await user.click(within(screen.getByRole('group', { name: 'Goes well with' })).getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Add the piece and the desk stand to the cart' }))
    await screen.findByText(/Added to your cart/)
    expect(calls.filter((c) => c.method === 'POST' && c.path === '/store/cart/').map((c) => c.body))
      .toEqual([{ quote: TOKEN }, { product: 'STAND-1-P', qty: 1 }])
  })

  it('rides out a failed check while pricing', async () => {
    const get = polls([quote(), READY])
    const { calls } = mockApi(routes(get))
    const user = await design()
    get.next([READY, 'error', quote({ status: 'pricing' }), quote({ status: 'priced', final_price: '1799.00' })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    await tick(POLL_MS * 6)
    expect(await screen.findByText('₹1,799', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path === `${Q}/price/`)).toHaveLength(1)
  })

  it('a retry while the server is still pricing follows it instead of asking again', async () => {
    const get = polls([quote(), READY])
    const { calls } = mockApi(routes(get, {
      [`POST ${Q}/price/`]: apiError(503, 'down', 'The shop is busy'),
    }))
    const user = await design()
    get.next([READY])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The shop is busy')
    get.next([quote({ status: 'pricing' }), quote({ status: 'pricing' }), quote({ status: 'priced', final_price: '1999.00' })])
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await tick(POLL_MS * 3)
    expect(await screen.findByText('₹1,999', { selector: 'strong' })).toBeInTheDocument()
    expect(calls.filter((c) => c.path === `${Q}/price/`)).toHaveLength(1) // the retry did not ask again
  })

  it('a price that comes back for a piece already changed is not shown', async () => {
    const get = polls([quote(), READY])
    mockApi(routes(get))
    const user = await design()
    get.next([READY, quote({ status: 'pricing' }), quote({ status: 'priced', final_price: '2499.00' })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    await screen.findByText(/Working out the exact print time/)
    // the controls are locked; should anything still change the piece, the price must not be kept for it
    const slider = screen.getByRole('slider', { name: 'Detail' })
    expect(slider).toBeDisabled()
    slider.removeAttribute('disabled')
    fireEvent.change(slider, { target: { value: '2' } })
    await tick(POLL_MS * 3)
    expect(screen.queryByText('₹2,499', { selector: 'strong' })).not.toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Get the final price' })).toBeInTheDocument()
  })

  it('quick changes send one estimate', async () => {
    const { calls } = mockApi(routes(polls([quote(), READY])))
    await design()
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    const before = calls.filter((c) => c.path === '/store/honeycomb/estimate/').length
    const slider = screen.getByRole('slider', { name: 'Contrast' })
    for (const value of ['1.6', '1.7', '1.8']) fireEvent.change(slider, { target: { value } })
    expect(screen.getByText('Updating the price…')).toBeInTheDocument()
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    expect(calls.filter((c) => c.path === '/store/honeycomb/estimate/').length).toBe(before + 1)
  })

  it('a reload comes back to the quote: its frame, settings and price, and the order waiting to be paid', async () => {
    window.sessionStorage.setItem('msm.store.honeycomb', TOKEN)
    const priced = quote({
      status: 'ordered', prepared_url: '/media/prepared.png', frame: { id: 5, name: 'Medium', shape: 'circle' },
      settings: { ...ENGINE.defaults, detail: 2 }, est_price: '2100.00', final_price: '2199.00',
    })
    mockApi(routes(polls([priced])))
    render(<App />)
    expect(await screen.findByLabelText('Preview of your honeycomb wall art')).toBeInTheDocument()
    expect(screen.getByRole('slider', { name: 'Detail' })).toHaveValue('2')
    expect(screen.getByRole('slider', { name: 'Detail' })).toBeDisabled() // ordered: the piece is fixed
    expect(screen.getByText('₹2,199', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.getByRole('form', { name: 'Checkout' })).toBeInTheDocument()
  })

  it('a saved quote that is gone starts afresh, quietly', async () => {
    window.sessionStorage.setItem('msm.store.honeycomb', TOKEN)
    mockApi(routes(polls([quote({ status: 'ordered', prepared_url: null })])))
    render(<App />)
    expect(await screen.findByText('Choose photo')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(savedHoneycombQuote()).toBeNull()
  })

  it('an equal-sided frame offers no orientation', async () => {
    mockApi(routes(polls([quote(), READY])))
    const user = await design()
    expect(screen.getByRole('radiogroup', { name: 'Orientation' })).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: 'Circle / oval' }))
    expect(screen.queryByRole('radiogroup', { name: 'Orientation' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('radiogroup', { name: 'Size' })).getByRole('radio', { checked: true }))
      .toHaveAccessibleName(/Medium · 224 × 224 mm · from ₹2,199/)
  })

  it('a photo that cannot be prepared says so in plain words', async () => {
    mockApi(routes(polls([quote({ status: 'failed', message: 'We could not prepare this photo. Try another one.' })])))
    await choosePhoto()
    await tick(POLL_MS + 50)
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not prepare this photo')
  })

  it('a prepared photo that fails to load can be tried again on the same quote', async () => {
    const { calls } = mockApi(routes(polls([quote(), READY])))
    vi.mocked(loadPrepared).mockRejectedValueOnce(new Error('Your prepared photo could not be loaded. Please try again.'))
    const user = await choosePhoto()
    await tick(POLL_MS * 2 + 50)
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded')
    expect(screen.queryByText('Choose photo')).not.toBeInTheDocument() // no second upload meanwhile
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('Preview of your honeycomb wall art')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/store/honeycomb/quotes/')).toHaveLength(1)
  })

  it('a picture the estimate cannot price shows a short note and the page keeps working', async () => {
    mockApi(routes(polls([quote(), READY]), {
      'POST /store/honeycomb/estimate/': apiError(400, 'bad_estimate', 'These figures do not fit this frame'),
    }))
    await design()
    await tick(ESTIMATE_DEBOUNCE_MS + 100)
    expect(await screen.findByText(/could not be worked out for this picture/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Get the final price' })).toBeEnabled()
  })
})

// line art (#310): the options as the server sends them since #309, and a prepared photo with its ink
const LINE_ENGINE: EngineNumbers = {
  ...ENGINE,
  defaults: { ...ENGINE.defaults, style: 'honeycomb', lines: 0.7, weight: 0.1, mesh: 4.5 },
  limits: { ...ENGINE.limits, lines: [0, 1], weight: [0, 0.6], mesh: [3.5, 6] },
  styles: ['honeycomb', 'line'], line_step: 0.25, line_grow: 0.4, line_min_area: 1, line_t: 1.6,
}
const LINE_OPTIONS: HoneycombOptions = {
  ...OPTIONS, engine: LINE_ENGINE,
  frames: [{ ...SMALL, from_price: '2299.00' }, CIRCLE],
}
function inked(): Prepared {
  const p = prepared()
  const I = new Uint8Array(p.w * p.h)
  for (let y = 0; y < p.h; y++) for (let x = 0; x < p.w; x++) I[y * p.w + x] = Math.abs(x - 30) < 3 && p.A[y * p.w + x] ? 255 : 0
  return { ...p, I }
}

const DUO_OPTIONS: HoneycombOptions = {
  ...OPTIONS,
  engine: { ...LINE_ENGINE, defaults: { ...LINE_ENGINE.defaults, dark: 0.36 },
    limits: { ...LINE_ENGINE.limits, dark: [0.15, 0.6] }, duo_wall: 0.5, duo_bg_wall: 0.5, duo_solid_t: 0.08,
    duo_ink: 150, stand_h: 16, stand_sink: 8, stand_taper: 2 },
}

describe('line art and black & white products', () => {
  it('line art: its own sliders, two colours, the strokes estimated and priced', async () => {
    window.history.pushState({}, '', '/photo/honeycomb/line')
    vi.mocked(loadPrepared).mockImplementation(async () => inked())
    const get = polls([quote(), READY])
    const { calls } = mockApi(routes(get, { 'GET /store/honeycomb/options/': { body: LINE_OPTIONS } }))
    const user = await design()
    expect(calls.find((c) => c.path === '/store/honeycomb/options/')!.query).toBe('style=line')
    expect(screen.queryByRole('radiogroup', { name: 'Style' })).not.toBeInTheDocument() // the page is the style
    expect(screen.queryByRole('slider', { name: 'Detail' })).not.toBeInTheDocument()
    for (const name of ['Lines', 'Line weight', 'Mesh']) expect(screen.getByRole('slider', { name })).toBeInTheDocument()
    expect(screen.getByText(/two colours: black lines on white/)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Small .* from ₹2,299/ })).toBeInTheDocument()
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    const body = calls.filter((c) => c.path === '/store/honeycomb/estimate/').at(-1)!.body as Record<string, unknown>
    expect(body).toMatchObject({ frame: 1, orient: 'portrait', style: 'line', mesh: 4.5 })
    expect(body.black_mm2).toBeGreaterThan(0)
    expect(body).not.toHaveProperty('lattice_mm2')
    get.next([READY, quote({ status: 'pricing' })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    await tick(50)
    const price = calls.find((c) => c.path === `${Q}/price/`)!.body as Record<string, unknown>
    expect(price).toMatchObject({ frame: 1, settings: { style: 'line', mesh: 4.5, lines: 0.7 } })
    expect(price.black_mm2).toBe(body.black_mm2) // the strokes priced are the strokes estimated
  })

  it('black & white: the tones and dark areas, two colours, the cell stats estimated', async () => {
    window.history.pushState({}, '', '/photo/honeycomb/duo')
    vi.mocked(loadPrepared).mockImplementation(async () => inked())
    const get = polls([quote(), READY])
    const { calls } = mockApi(routes(get, { 'GET /store/honeycomb/options/': { body: DUO_OPTIONS } }))
    const user = await design()
    expect(screen.getByRole('heading', { name: 'Black & white', level: 1 })).toBeInTheDocument()
    for (const name of ['Detail', 'Brightness', 'Contrast', 'Dark areas']) {
      expect(screen.getByRole('slider', { name })).toBeInTheDocument()
    }
    expect(screen.queryByRole('slider', { name: 'Lines' })).not.toBeInTheDocument()
    expect(screen.getByText(/two colours: black and white/)).toBeInTheDocument()
    expect(screen.getByText(/Shown on a white wall/)).toBeInTheDocument()
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    const body = calls.filter((c) => c.path === '/store/honeycomb/estimate/').at(-1)!.body as Record<string, unknown>
    expect(body).toMatchObject({ frame: 1, orient: 'portrait', style: 'duo' })
    expect(body.lattice_mm2).toBeGreaterThan(0)
    fireEvent.change(screen.getByRole('slider', { name: 'Dark areas' }), { target: { value: '0.5' } })
    get.next([READY, quote({ status: 'pricing' })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    await tick(50)
    const price = calls.find((c) => c.path === `${Q}/price/`)!.body as Record<string, unknown>
    expect(price).toMatchObject({ frame: 1, settings: { style: 'duo', dark: 0.5 } })
    expect(price.lattice_mm2).toBeGreaterThan(0)
    expect(price.wall_mm).toBeGreaterThan(0)
    expect(price).not.toHaveProperty('black_mm2')
  })

  it('a two-colour product needs a photo with its ink: an older one asks to upload again', async () => {
    window.history.pushState({}, '', '/photo/honeycomb/duo')
    vi.mocked(loadPrepared).mockImplementation(async () => prepared()) // grey and mask only
    const { calls } = mockApi(routes(polls([quote(), READY]), { 'GET /store/honeycomb/options/': { body: DUO_OPTIONS } }))
    await design()
    expect(screen.getByRole('note')).toHaveTextContent('Upload your photo again to use black & white')
    expect(screen.getByRole('button', { name: 'Get the final price' })).toBeDisabled()
    await tick(ESTIMATE_DEBOUNCE_MS + 50)
    expect(calls.some((c) => c.path === '/store/honeycomb/estimate/')).toBe(false)
  })

  it('a piece priced as another product goes back to that product, and says how to make the other', async () => {
    vi.mocked(loadPrepared).mockImplementation(async () => inked())
    window.sessionStorage.setItem('msm.store.honeycomb', TOKEN)
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const priced = quote({ status: 'priced', prepared_url: '/media/prepared.png', frame: { id: 1, name: 'Small', shape: 'rect' },
      settings: { ...LINE_ENGINE.defaults, style: 'line', orient: 'portrait' }, final_price: '2799.00' })
    mockApi(routes(polls([priced]), { 'GET /store/honeycomb/options/': { body: LINE_OPTIONS } }))
    render(<App />)
    await screen.findByLabelText('Preview of your honeycomb wall art')
    expect(window.location.pathname).toBe('/photo/honeycomb/line')
    expect(screen.getByText(/two colours: black lines on white/)).toBeInTheDocument()
    expect(await screen.findByText('₹2,799')).toBeInTheDocument()
    expect(screen.getByText(/You have a line art on honeycomb piece in progress/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Make a honeycomb (all black) instead' }))
    expect(window.location.pathname).toBe('/photo/honeycomb/honeycomb')
    expect(savedHoneycombQuote()).toBeNull()
  })

  it('the products page: a ready photo carries on with any product; a price it cannot read is not "coming soon"',
    async () => {
      window.history.pushState({}, '', '/photo/honeycomb')
      window.sessionStorage.setItem('msm.store.honeycomb', TOKEN)
      mockApi(routes(polls([READY]), {
        'GET /store/honeycomb/options/?style=duo': { status: 503, body: { error: { code: 'down', message: 'Down', fields: {} } } },
      }))
      render(<App />)
      expect(await screen.findByText('Your photo is ready: pick a product below to carry on with it.')).toBeInTheDocument()
      const duo = within(screen.getByRole('list', { name: 'Honeycomb portraits' })).getAllByRole('link')[0]
      expect(await within(duo).findByText('See the prices inside')).toBeInTheDocument()
    })

  it('the products page offers to carry on with a piece in progress', async () => {
    window.history.pushState({}, '', '/photo/honeycomb')
    window.sessionStorage.setItem('msm.store.honeycomb', TOKEN)
    const priced = quote({ status: 'priced', prepared_url: '/media/prepared.png', frame: { id: 1, name: 'Small', shape: 'rect' },
      settings: { ...DUO_OPTIONS.engine.defaults, style: 'duo', orient: 'portrait' }, final_price: '2799.00' })
    mockApi(routes(polls([priced])))
    render(<App />)
    expect(await screen.findByRole('link', { name: 'Carry on with your black & white' }))
      .toHaveAttribute('href', '/photo/honeycomb/duo')
  })
})
