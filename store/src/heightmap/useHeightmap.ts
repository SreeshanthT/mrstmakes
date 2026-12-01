import { useCallback, useEffect, useRef, useState } from 'react'
import type { LithophaneParams, Stats } from './geometry'
import type { AdjustRequest, CropBox, LoadRequest, WorkerRequest, WorkerResponse } from './protocol'

export interface Model {
  heightmap: Float64Array
  nx: number
  ny: number
  stats: Stats
  /** the JPEG to upload and the crop this model was built from: they always travel together */
  photo: Blob
  crop: CropBox
  /** the settings and the size it was built for (not whatever is on screen when it arrives) */
  params: LithophaneParams
  sizeId: number
}

/** Made by a function so tests can swap the worker for a fake (jsdom has no workers). */
export type WorkerFactory = () => Worker

const defaultFactory: WorkerFactory = () =>
  new Worker(new URL('./heightmap.worker.ts', import.meta.url), { type: 'module' })
let currentFactory: WorkerFactory = defaultFactory

/** Tests only: build the worker with this instead (null puts the real one back). */
export function setWorkerFactory(factory: WorkerFactory | null) {
  currentFactory = factory ?? defaultFactory
}

/**
 * Owns the heightmap worker. `load` sends a new photo or crop, `adjust` new brightness or contrast; only the
 * newest answer is kept, so dragging a slider never shows an older model.
 */
export function useHeightmap() {
  const [factory] = useState(() => currentFactory)
  const worker = useRef<Worker | null>(null)
  const latest = useRef(0)
  const [model, setModel] = useState<Model | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const w = factory()
    worker.current = w
    w.onmessage = (event: MessageEvent<WorkerResponse>) => {
      const answer = event.data
      if (answer.id !== latest.current) return // an older request: a newer one is on its way
      setBusy(false)
      if (answer.type === 'error') {
        setError(answer.message)
        return
      }
      setError(null)
      setModel({
        heightmap: answer.heightmap, nx: answer.nx, ny: answer.ny, stats: answer.stats,
        photo: answer.photo, crop: answer.crop, params: answer.params, sizeId: answer.sizeId,
      })
    }
    return () => {
      w.terminate()
      worker.current = null
    }
  }, [factory])

  const send = useCallback((request: LoadRequest | AdjustRequest, transfer: Transferable[] = []) => {
    latest.current += 1
    setBusy(true)
    worker.current?.postMessage({ ...request, id: latest.current } as WorkerRequest, transfer)
  }, [])

  const load = useCallback(
    (bitmap: ImageBitmap, crop: CropBox, params: LithophaneParams, sizeId: number) =>
      send({ type: 'load', bitmap, crop, params, sizeId }, [bitmap]),
    [send],
  )
  const adjust = useCallback(
    (params: LithophaneParams, sizeId: number) => send({ type: 'adjust', params, sizeId }),
    [send],
  )

  return { model, busy, error, load, adjust }
}
