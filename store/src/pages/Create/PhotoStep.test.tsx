import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { LithophaneOptions } from '../../api/types'
import type { WorkerRequest, WorkerResponse } from '../../heightmap/protocol'
import { setWorkerFactory } from '../../heightmap/useHeightmap'
import { mockApi } from '../../test/api'
import { readSavedQuote, saveQuote } from './quoteSession'

const OPTIONS: LithophaneOptions = {
  currency: 'INR',
  turnaround_days: 7,
  sizes: [
    {
      id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait',
      min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '', addon_price: '0.00',
      from_price: '219.00',
    },
  ],
}

/** Stands in for the heightmap worker: records requests, answers when told to. */
class FakeWorker {
  sent: WorkerRequest[] = []
  onmessage: ((e: MessageEvent<WorkerResponse>) => void) | null = null
  postMessage(msg: WorkerRequest) {
    this.sent.push(msg)
  }
  terminate() {}
  answer(extra: Partial<WorkerResponse> = {}, index = this.sent.length - 1) {
    const last = this.sent[index]
    const reply = {
      id: last.id, type: 'built', heightmap: new Float64Array(4), nx: 250, ny: 375,
      stats: { volume_mm3: 30000, max_thickness: 3, footprint: [100, 150], detail_mm: 7000 },
      photo: new Blob(['jpeg']), crop: { x: 200, y: 0, width: 800, height: 1200 },
      params: last.params, sizeId: last.sizeId, ...extra,
    } as WorkerResponse
    act(() => this.onmessage?.({ data: reply } as MessageEvent<WorkerResponse>))
  }
}

let worker: FakeWorker

beforeEach(() => {
  window.history.pushState(null, '', '/photo/lithophane') // the lithophane shop (#301)
  worker = new FakeWorker()
  setWorkerFactory(() => worker as unknown as Worker)
  vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 1200, height: 1200, close() {} })))
  URL.createObjectURL = vi.fn(() => 'blob:photo')
  URL.revokeObjectURL = vi.fn()
})

afterEach(() => setWorkerFactory(null))

async function openSize() {
  mockApi({ 'GET /store/lithophane/options/': { body: OPTIONS } })
  const user = userEvent.setup({ applyAccept: false })
  render(<App />)
  await user.click(await screen.findByRole('button', { name: /Choose 10 x 15 cm/ }))
  return user
}

const photo = (name = 'me.jpg', type = 'image/jpeg') => new File(['x'], name, { type })

describe('photo step', () => {
  it('builds the model in the worker from a centred crop as soon as a photo is chosen', async () => {
    const user = await openSize()
    const step = screen.getByRole('region', { name: 'Your photo' })
    await user.upload(within(step).getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    const load = worker.sent[0]
    expect(load.type).toBe('load')
    // a square photo cropped to 100 x 150 mm (2:3) from the centre
    expect(load.type === 'load' && load.crop).toEqual({ x: 200, y: 0, width: 800, height: 1200 })
    expect(load.type === 'load' && load.params).toMatchObject({ widthMm: 100, heightMm: 150, minMm: 0.8, maxMm: 3 })
    expect(within(screen.getByRole('region', { name: 'Your photo' })).getByRole('status')).toHaveTextContent('Preparing your lithophane')
    worker.answer()
    expect(within(screen.getByRole('region', { name: 'Your photo' })).getByRole('status')).toHaveTextContent('Model ready: 251 × 376 points, 0.8–3 mm thick, 30.0 cm³ of plastic.')
  })

  it('brightness and contrast rebuild in the worker without reloading the photo', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    worker.answer()
    fireEvent.change(screen.getByLabelText('Brightness'), { target: { value: '0.05' } })
    const last = worker.sent[worker.sent.length - 1]
    expect(last.type).toBe('adjust')
    expect(last.type === 'adjust' && last.params.brightness).toBeCloseTo(0.05)
  })

  it('refuses HEIC with a plain message and never starts the worker', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo('IMG_0001.HEIC', 'image/heic'))
    expect(await screen.findByRole('alert')).toHaveTextContent('HEIC')
    expect(worker.sent).toHaveLength(0)
  })

  it('refuses a photo over 40 megapixels', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 8000, height: 6000, close() {} })))
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    expect(await screen.findByRole('alert')).toHaveTextContent('40 megapixels')
    expect(worker.sent).toHaveLength(0)
  })

  it('shows a worker error', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    const last = worker.sent[0]
    act(() => worker.onmessage?.({ data: { id: last.id, type: 'error', message: 'The photo could not be prepared.' } } as MessageEvent<WorkerResponse>))
    expect(screen.getByRole('alert')).toHaveTextContent('could not be prepared')
  })

  it('a load uses the sliders as they are when it is sent', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    fireEvent.change(screen.getByLabelText('Contrast'), { target: { value: '1.5' } })
    expect(worker.sent[0].params.contrast).toBe(1)
    expect(worker.sent[1]).toMatchObject({ type: 'adjust', params: { contrast: 1.5 } })
  })

  it('decodes the photo once when it is chosen', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    expect(createImageBitmap).toHaveBeenCalledTimes(1)
  })

  it('another size keeps the photo and re-crops it to the new shape and thickness', async () => {
    const square = {
      ...OPTIONS.sizes[0], id: 3, name: '12 x 12 cm', width_mm: '120.0', height_mm: '120.0',
      orientation: 'square' as const, max_thickness_mm: '3.20',
    }
    mockApi({ 'GET /store/lithophane/options/': { body: { ...OPTIONS, sizes: [...OPTIONS.sizes, square] } } })
    const user = userEvent.setup({ applyAccept: false })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /Choose 10 x 15 cm/ }))
    const picker = screen.getByRole('group', { name: 'Size' })
    expect(within(picker).getAllByRole('radio').map((r) => (r as HTMLInputElement).value)).toEqual(['2', '3'])
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    await user.click(within(picker).getByRole('radio', { name: /12 x 12 cm/ }))
    await vi.waitFor(() => expect(worker.sent).toHaveLength(2))
    const reload = worker.sent[1]
    expect(reload.type).toBe('load')
    // a 1200 x 1200 photo cropped to a square is the whole photo; the thickness is the new size's
    expect(reload.type === 'load' && reload.crop).toEqual({ x: 0, y: 0, width: 1200, height: 1200 })
    expect(reload.params).toMatchObject({ widthMm: 120, heightMm: 120, maxMm: 3.2 })
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('12 x 12 cm')
  })

  it('a late model for the old size is never priced against the new one', async () => {
    const square = {
      ...OPTIONS.sizes[0], id: 3, name: '12 x 12 cm', width_mm: '120.0', height_mm: '120.0',
      orientation: 'square' as const,
    }
    const { calls } = mockApi({
      'GET /store/lithophane/options/': { body: { ...OPTIONS, sizes: [...OPTIONS.sizes, square] } },
      'POST /store/lithophane/estimate/': { body: { price: '299.00', eta_days: 1, currency: 'INR' } },
    })
    const user = userEvent.setup({ applyAccept: false })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /Choose 10 x 15 cm/ }))
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    await user.click(screen.getByRole('radio', { name: /12 x 12 cm/ }))
    await vi.waitFor(() => expect(worker.sent).toHaveLength(2))
    worker.answer({}, 0) // the first size's model arrives late, after the switch
    await new Promise((r) => setTimeout(r, 400)) // past the estimate's pause
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0)
    worker.answer({}, 1) // the new size's model
    expect(await screen.findByText('₹299')).toBeInTheDocument()
    expect(screen.getByText(/about 1 day after/)).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST').map((c) => (c.body as { size: number }).size)).toEqual([3])
  })

  it('a new model drops a quote made for the old one', async () => {
    const user = await openSize()
    await user.upload(screen.getByLabelText(/Choose a photo/), photo())
    await vi.waitFor(() => expect(worker.sent).toHaveLength(1))
    worker.answer()
    saveQuote({ token: 'old-token', sizeId: 2 }) // a quote was made for that model
    fireEvent.change(screen.getByLabelText('Brightness'), { target: { value: '0.2' } })
    worker.answer()
    expect(readSavedQuote()).toBeNull()
  })
})

