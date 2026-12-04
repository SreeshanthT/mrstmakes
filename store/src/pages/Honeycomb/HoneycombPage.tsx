import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { honeycomb, type Frame, type HcQuote } from '../../api/honeycomb'
import { upload } from '../../api/quotes'
import { formatPrice } from '../../format'
import {
  cellStats, draw, makeCells, panBy, type EngineNumbers, type Prepared, type Settings, type Spec,
} from '../../honeycomb/cells'
import { canvasPng, loadPrepared } from '../../honeycomb/loadPrepared'
import { rememberHoneycombQuote } from '../../honeycomb/session'
import { useApi } from '../../useApi'
import PhotoUpload, { POLL_MS } from './PhotoUpload'

const SHAPES: { shape: Frame['shape']; label: string }[] = [
  { shape: 'rect', label: 'Rectangle' },
  { shape: 'hexagon', label: 'Hexagon' },
  { shape: 'circle', label: 'Circle / oval' },
]
export const ESTIMATE_DEBOUNCE_MS = 400
const WALL = '#f6f5f1'

type Price =
  | { state: 'idle' }
  | { state: 'pricing' }
  | { state: 'priced'; quote: HcQuote }
  | { state: 'problem'; message: string }

/**
 * Honeycomb wall art: upload a portrait, pick the frame, adjust the picture on a live preview with an instant
 * price, then get the exact price from the real print (docs/honeycomb.md "Customer flow").
 */
export default function HoneycombPage() {
  const { data, error, loading, reload } = useApi((signal) => honeycomb.options(signal))
  const [token, setToken] = useState<string | null>(null)
  const [prepared, setPrepared] = useState<Prepared | null>(null)
  const [loadProblem, setLoadProblem] = useState<string | null>(null)

  async function ready(quoteToken: string, url: string) {
    try {
      setPrepared(await loadPrepared(url))
      setToken(quoteToken)
      rememberHoneycombQuote(quoteToken)
      setLoadProblem(null)
    } catch (err) {
      setLoadProblem(errorMessage(err))
    }
  }

  return (
    <>
      <h1>Your portrait as honeycomb wall art</h1>
      <p className="lead">
        A black honeycomb lattice that draws your photo on a white wall. Upload a portrait, shape it, and see the
        price before you order.
      </p>
      {error ? (
        <div className="banner" role="alert">
          <p>{errorMessage(error)}</p>
          <button type="button" className="btn btn-secondary" onClick={reload}>
            Try again
          </button>
        </div>
      ) : loading && !data ? (
        <p role="status">Loading frames…</p>
      ) : data && data.frames.length === 0 ? (
        <p>New frames are coming soon. Please check back.</p>
      ) : data && prepared && token ? (
        <Designer frames={data.frames} engine={data.engine} etaDays={data.eta_days} prepared={prepared} token={token}
          onStartAgain={() => {
            rememberHoneycombQuote(null)
            setPrepared(null)
            setToken(null)
          }} />
      ) : (
        <>
          <PhotoUpload onReady={(t, url) => void ready(t, url)} />
          {loadProblem && (
            <p className="problem" role="alert">
              {loadProblem}
            </p>
          )}
        </>
      )}
    </>
  )
}

function Designer({ frames, engine, etaDays, prepared, token, onStartAgain }: {
  frames: Frame[]
  engine: EngineNumbers
  etaDays: number
  prepared: Prepared
  token: string
  onStartAgain: () => void
}) {
  const shapes = SHAPES.filter((s) => frames.some((f) => f.shape === s.shape))
  const [frameId, setFrameId] = useState(frames[0].id)
  const frame = frames.find((f) => f.id === frameId) ?? frames[0]
  const [settings, setSettings] = useState<Settings>({ ...engine.defaults, orient: frame.orientations[0].orient })
  const orientation = frame.orientations.find((o) => o.orient === settings.orient) ?? frame.orientations[0]
  const spec: Spec = orientation
  const cells = useMemo(() => makeCells(prepared, settings, engine, spec), [prepared, settings, engine, spec])
  const stats = useMemo(() => cellStats(cells, spec), [cells, spec])
  const [estimate, setEstimate] = useState<{ price: string } | { problem: string } | null>(null)
  const [price, setPrice] = useState<Price>({ state: 'idle' })
  const canvas = useRef<HTMLCanvasElement>(null)
  const drag = useRef<{ x: number; y: number; panx: number; pany: number } | null>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  // a change after pricing needs a new final price
  const pieceKey = `${frame.id}|${JSON.stringify(settings)}`
  const pricedKey = useRef<string | null>(null)
  useEffect(() => {
    if (pricedKey.current && pricedKey.current !== pieceKey) {
      pricedKey.current = null
      setPrice({ state: 'idle' })
    }
  }, [pieceKey])

  // the instant price, once the picture settles
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => {
      honeycomb
        .estimate({ frame: frame.id, orient: orientation.orient, lattice_mm2: stats.lattice_mm2,
          wall_mm: stats.wall_mm }, controller.signal)
        .then((answer) => setEstimate({ price: answer.price }))
        .catch((err: unknown) => {
          if (err instanceof DOMException && err.name === 'AbortError') return
          setEstimate({ problem: err instanceof ApiError && err.code === 'bad_estimate'
            ? 'The price could not be worked out for this picture; try another setting.'
            : errorMessage(err) })
        })
    }, ESTIMATE_DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [frame.id, orientation.orient, stats.lattice_mm2, stats.wall_mm])

  // the live preview
  useEffect(() => {
    const el = canvas.current
    const ctx = el?.getContext('2d')
    if (!el || !ctx) return
    const [ow, oh] = spec.outer
    const width = el.parentElement?.clientWidth || 480
    const scale = Math.min(width / ow, 560 / oh)
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    el.width = Math.round(ow * scale * dpr)
    el.height = Math.round(oh * scale * dpr)
    el.style.width = `${ow * scale}px`
    el.style.height = `${oh * scale}px`
    ctx.clearRect(0, 0, el.width, el.height)
    draw(ctx, cells, spec, el.width / ow, { seam: true })
  }, [cells, spec])

  function pickShape(shape: Frame['shape']) {
    const next = frames.find((f) => f.shape === shape && f.orientations.some((o) => o.orient === settings.orient))
      ?? frames.find((f) => f.shape === shape)
    if (next) pickFrame(next)
  }

  function pickFrame(next: Frame) {
    setFrameId(next.id)
    if (!next.orientations.some((o) => o.orient === settings.orient)) {
      setSettings((s) => ({ ...s, orient: next.orientations[0].orient }))
    }
  }

  function set<K extends keyof Settings>(key: K, value: Settings[K]) {
    setSettings((s) => ({ ...s, [key]: value }))
  }

  function onPointerDown(e: React.PointerEvent<HTMLCanvasElement>) {
    drag.current = { x: e.clientX, y: e.clientY, panx: settings.panx, pany: settings.pany }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  function onPointerMove(e: React.PointerEvent<HTMLCanvasElement>) {
    const start = drag.current
    if (!start) return
    const width = e.currentTarget.getBoundingClientRect().width || 1
    const mmPerPx = spec.outer[0] / width
    const next = panBy(prepared, spec, settings, start, (e.clientX - start.x) * mmPerPx, (e.clientY - start.y) * mmPerPx)
    setSettings((s) => ({ ...s, ...next }))
  }

  async function previewPng(): Promise<Blob | null> {
    const [ow, oh] = spec.outer
    const out = document.createElement('canvas')
    out.width = Math.round(ow * 4)
    out.height = Math.round(oh * 4)
    const ctx = out.getContext('2d')
    if (!ctx) return null
    ctx.fillStyle = WALL
    ctx.fillRect(0, 0, out.width, out.height)
    draw(ctx, cells, spec, out.width / ow)
    return canvasPng(out)
  }

  async function finalPrice() {
    const key = pieceKey
    setPrice({ state: 'pricing' })
    try {
      const asked = await honeycomb.price(token, { frame: frame.id, settings, lattice_mm2: stats.lattice_mm2,
        wall_mm: stats.wall_mm })
      const png = await previewPng()
      if (png) await upload(asked.preview_upload_url, png, 'image/png').catch(() => undefined) // kept with the order
      let quote: HcQuote = asked
      while (quote.status === 'pricing') {
        await new Promise((r) => setTimeout(r, POLL_MS))
        if (!alive.current) return
        quote = await honeycomb.get(token)
      }
      if (!alive.current) return
      if (quote.status === 'priced') {
        pricedKey.current = key
        setPrice({ state: 'priced', quote })
      } else {
        setPrice({ state: 'problem', message: quote.message || 'The price could not be worked out. Please try again.' })
      }
    } catch (err) {
      if (alive.current) setPrice({ state: 'problem', message: errorMessage(err) })
    }
  }

  async function accept() {
    try {
      const quote = await honeycomb.accept(token)
      setPrice({ state: 'priced', quote })
    } catch (err) {
      setPrice({ state: 'problem', message: errorMessage(err) })
    }
  }

  const sizes = frames.filter((f) => f.shape === frame.shape)
  const [ow, oh] = spec.outer
  return (
    <div className="honeycomb">
      <div className="honeycomb-stage">
        <canvas ref={canvas} className="honeycomb-canvas" aria-label="Preview of your honeycomb wall art"
          onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={() => (drag.current = null)}
          onPointerCancel={() => (drag.current = null)} />
        <p className="muted">
          {Math.round(ow)} × {Math.round(oh)} mm · {stats.cells.toLocaleString('en-IN')} cells
          {spec.panels === 2 ? ' · printed in two panels, joined at the back' : ' · drag the picture to move it'}
        </p>
      </div>
      <div className="honeycomb-controls">
        {shapes.length > 1 && (
          <fieldset>
            <legend>Shape</legend>
            {shapes.map((s) => (
              <label key={s.shape} className="choice">
                <input type="radio" name="shape" checked={frame.shape === s.shape} onChange={() => pickShape(s.shape)} />
                {s.label}
              </label>
            ))}
          </fieldset>
        )}
        <fieldset>
          <legend>Size</legend>
          {sizes.map((f) => {
            const o = f.orientations.find((x) => x.orient === settings.orient) ?? f.orientations[0]
            return (
              <label key={f.id} className="choice">
                <input type="radio" name="size" checked={f.id === frame.id} onChange={() => pickFrame(f)} />
                {f.name} · {Math.round(o.outer_mm[0])} × {Math.round(o.outer_mm[1])} mm
                {o.panels === 2 ? ' · 2 panels' : ''}
                {f.from_price ? ` · from ${formatPrice(f.from_price)}` : ''}
              </label>
            )
          })}
        </fieldset>
        {frame.orientations.length > 1 && (
          <fieldset>
            <legend>Orientation</legend>
            {frame.orientations.map((o) => (
              <label key={o.orient} className="choice">
                <input type="radio" name="orient" checked={settings.orient === o.orient}
                  onChange={() => set('orient', o.orient)} />
                {o.orient === 'portrait' ? 'Portrait' : 'Landscape'}
              </label>
            ))}
          </fieldset>
        )}
        <div className="sliders">
          {(['detail', 'brightness', 'contrast', 'zoom'] as const).map((key) => {
            const [low, high] = engine.limits[key]
            return (
              <label key={key}>
                {key === 'detail' ? 'Detail' : key[0].toUpperCase() + key.slice(1)}
                <input type="range" min={low} max={high} step={key === 'detail' ? 1 : 0.05} value={settings[key]}
                  onChange={(e) => set(key, Number(e.target.value))} />
              </label>
            )
          })}
          <button type="button" className="link-button"
            onClick={() => setSettings({ ...engine.defaults, orient: settings.orient })}>
            Reset the picture
          </button>
        </div>
        <section aria-label="Price" className="honeycomb-price">
          {estimate && 'price' in estimate && (
            <p>
              About <strong>{formatPrice(estimate.price)}</strong> · ready to ship in about {etaDays} days
            </p>
          )}
          {estimate && 'problem' in estimate && <p className="muted">{estimate.problem}</p>}
          {price.state === 'idle' && (
            <button type="button" className="btn btn-primary" onClick={() => void finalPrice()}>
              Get the final price
            </button>
          )}
          {price.state === 'pricing' && (
            <p role="status">Working out the exact print time and filament… this takes a minute or two.</p>
          )}
          {price.state === 'problem' && (
            <>
              <p className="problem" role="alert">
                {price.message}
              </p>
              <button type="button" className="btn btn-secondary" onClick={() => void finalPrice()}>
                Try again
              </button>
            </>
          )}
          {price.state === 'priced' && price.quote.final_price && (
            <div role="status">
              <p>
                Final price: <strong>{formatPrice(price.quote.final_price)}</strong>
              </p>
              {price.quote.needs_acceptance ? (
                <>
                  <p className="muted">This is more than the estimate, because of the detail in your picture.</p>
                  <button type="button" className="btn btn-primary" onClick={() => void accept()}>
                    Accept {formatPrice(price.quote.final_price)}
                  </button>
                </>
              ) : (
                <p className="muted">Ordering opens soon: your design is saved in this tab.</p>
              )}
            </div>
          )}
        </section>
        <button type="button" className="link-button" onClick={onStartAgain}>
          Use another photo
        </button>
      </div>
    </div>
  )
}
