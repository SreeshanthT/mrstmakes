import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SizeOption } from '../../api/types'
import { centreCrop } from '../../heightmap/crop'
import type { WorkerRequest } from '../../heightmap/protocol'
import { setWorkerFactory } from '../../heightmap/useHeightmap'
import DesignPreview from './DesignPreview'

vi.mock('../../preview/PreviewCanvas', () => ({ default: () => <p>3D preview</p> }))

class FakeWorker {
  sent: WorkerRequest[] = []
  onmessage: ((e: MessageEvent) => void) | null = null
  postMessage(msg: WorkerRequest) {
    this.sent.push(msg)
  }
  terminate() {}
}

const size = (id: number, w: string, h: string): SizeOption => ({
  id, name: `${w} x ${h}`, width_mm: w, height_mm: h, orientation: 'portrait', min_thickness_mm: '0.80',
  max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '', addon_price: '0.00', from_price: null,
})
const URL_ = '/media/catalog/designs/9/art.png?token=g'

let worker: FakeWorker
let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  worker = new FakeWorker()
  setWorkerFactory(() => worker as unknown as Worker)
  vi.stubGlobal('createImageBitmap', vi.fn(async () => ({ width: 1000, height: 1000, close() {} })))
  fetchMock = vi.fn(async () => new Response(new Blob(['png']), { status: 200 }))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => setWorkerFactory(null))

describe('design preview', () => {
  it('downloads the artwork once and crops it for each size like the server', async () => {
    const { rerender } = render(<DesignPreview imageUrl={URL_} size={size(2, '100.0', '150.0')} />)
    await waitFor(() => expect(worker.sent).toHaveLength(1))
    expect(worker.sent[0]).toMatchObject({
      type: 'load', sizeId: 2, crop: centreCrop(1000, 1000, 100 / 150),
      params: { widthMm: 100, heightMm: 150, minMm: 0.8, maxMm: 3, borderMm: 3, brightness: 0, contrast: 1 },
    })
    rerender(<DesignPreview imageUrl={URL_} size={size(3, '150.0', '150.0')} />)
    await waitFor(() => expect(worker.sent).toHaveLength(2))
    expect(worker.sent[1]).toMatchObject({ sizeId: 3, crop: { x: 0, y: 0, width: 1000, height: 1000 } })
    expect(fetchMock).toHaveBeenCalledTimes(1) // the link lasts minutes: no second download
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ mode: 'cors' })
  })

  it('falls back to the picture when the artwork cannot be read', async () => {
    fetchMock.mockResolvedValueOnce(new Response('', { status: 403 }))
    render(<DesignPreview imageUrl={URL_} size={size(2, '100.0', '150.0')} />)
    expect(await screen.findByText(/3D preview is not available here/)).toBeInTheDocument()
    expect(worker.sent).toHaveLength(0)
  })
})

describe('centre crop', () => {
  it('rounds the side half up and the offset down, as the server does', () => {
    // 1000 * 100/150 = 666.67 -> 667 wide, (1000 - 667) // 2 = 166
    expect(centreCrop(1000, 1000, 100 / 150)).toEqual({ x: 166, y: 0, width: 667, height: 1000 })
    // a tie: 101 * 0.5 = 50.5 -> 51 (half up, not to even), (101 - 51) // 2 = 25
    expect(centreCrop(101, 101, 0.5)).toEqual({ x: 25, y: 0, width: 51, height: 101 })
    expect(centreCrop(1000, 2000, 1)).toEqual({ x: 0, y: 500, width: 1000, height: 1000 })
  })
})
