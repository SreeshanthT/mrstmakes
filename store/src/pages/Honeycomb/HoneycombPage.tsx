import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { honeycomb, type Frame, type HcQuote, type HcStatus } from '../../api/honeycomb'
import { upload } from '../../api/quotes'
import { formatPrice } from '../../format'
import {
  cellStats, draw, makeCells, panBy, type EngineNumbers, type Prepared, type Settings, type Spec,
} from '../../honeycomb/cells'
import { canvasPng, loadPrepared } from '../../honeycomb/loadPrepared'
import { rememberHoneycombQuote, savedHoneycombQuote } from '../../honeycomb/session'
import { useApi } from '../../useApi'
import CheckoutForm from '../Checkout/CheckoutForm'
import PhotoUpload, { POLL_MS } from './PhotoUpload'

const SHAPES: { shape: Frame['shape']; label: string }[] = [
  { shape: 'rect', label: 'Rectangle' },
  { shape: 'hexagon', label: 'Hexagon' },
  { shape: 'circle', label: 'Circle / oval' },
]
export const ESTIMATE_DEBOUNCE_MS = 400
const POLL_ERRORS = 5 // a phone losing the network for a moment must not lose a price being worked out
const WALL = '#f6f5f1'

type Price =
  | { state: 'idle' }
  | { state: 'pricing' }
  | { state: 'priced'; quote: HcQuote }
  | { state: 'problem'; message: string }

const SLIDERS: { key: keyof Settings; label: string; step: number; text: (v: number) => string }[] = [
  { key: 'detail', label: 'Detail', step: 1, text: (v) => `Detail ${v} of 5` },
  { key: 'brightness', label: 'Brightness', step: 0.05, text: (v) => `Brightness ${v > 0 ? '+' : ''}${v.toFixed(2)}` },
  { key: 'contrast', label: 'Contrast', step: 0.05, text: (v) => `Contrast ${v.toFixed(2)}` },
  { key: 'zoom', label: 'Zoom', step: 0.05, text: (v) => `Zoom ${v.toFixed(2)} times` },
  { key: 'panx', label: 'Move sideways', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'left' : 'right'}` },
  { key: 'pany', label: 'Move up or down', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'up' : 'down'}` },
]

/** Poll the quote while it is in `waiting`, riding out a few failed checks in a row; null if unmounted. */
async function pollQuote(token: string, waiting: HcStatus, alive: { current: boolean }): Promise<HcQuote | null> {
  let errors = 0
  for (;;) {
    await new Promise((r) => setTimeout(r, POLL_MS * (1 + errors)))
    if (!alive.current) return null
    try {
      const quote = await honeycomb.get(token)
      errors = 0
      if (quote.status !== waiting) return quote
    } catch (err) {
      errors += 1
      if (errors >= POLL_ERRORS || (err instanceof ApiError && err.status >= 400 && err.status < 500)) throw err
    }
  }
}

/**
 * Honeycomb wall art: upload a portrait, pick the frame, adjust the picture on a live preview with an instant
 * price, then get the exact price from the real print (docs/honeycomb.md "Customer flow").
 */
export default function HoneycombPage() {
  const { data, error, loading, reload } = useApi((signal) => honeycomb.options(signal))
  const [token, setToken] = useState<string | null>(null)
  const [prepared, setPrepared] = useState<Prepared | null>(null)
  const [opening, setOpening] = useState<'loading' | { problem: string } | null>(null)
  // a quote from before a reload: where it was (frame, settings, its price, an order not paid yet)
  const [resume, setResume] = useState<HcQuote | null>(null)

  useEffect(() => {
    const saved = savedHoneycombQuote()
    if (saved) void open(saved, undefined, true)
    // only once, on arrival
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function open(quoteToken: string, url?: string, resuming = false) {
    setToken(quoteToken)
    rememberHoneycombQuote(quoteToken)
    setOpening('loading')
    try {
      // a retry or a reload asks for a fresh link: the first one lasts only minutes
      let link = url
      if (!link) {
        const quote = await honeycomb.get(quoteToken)
        if (resuming && !quote.prepared_url) { // paid, expired or gone: start afresh, quietly
          startAgain()
          return
        }
        link = quote.prepared_url ?? undefined
        setResume(quote)
      }
      if (!link) throw new Error('This photo is no longer available. Please upload it again.')
      setPrepared(await loadPrepared(link))
      setOpening(null)
    } catch (err) {
      if (resuming && err instanceof ApiError && err.status === 404) {
        startAgain()
        return
      }
      // loadPrepared's own errors are already plain sentences
      setOpening({ problem: err instanceof Error && !(err instanceof ApiError) ? err.message : errorMessage(err) })
    }
  }

  function startAgain() {
    rememberHoneycombQuote(null)
    setPrepared(null)
    setToken(null)
    setOpening(null)
    setResume(null)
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
          resume={resume} onStartAgain={startAgain} />
      ) : token && opening ? (
        opening === 'loading' ? (
          <p role="status">Loading your picture…</p>
        ) : (
          <div className="banner" role="alert">
            <p>{opening.problem}</p>
            <button type="button" className="btn btn-secondary" onClick={() => void open(token)}>
              Try again
            </button>
            <button type="button" className="link-button" onClick={startAgain}>
              Use another photo
            </button>
          </div>
        )
      ) : (
        <PhotoUpload onReady={(t, url) => void open(t, url)} />
      )}
    </>
  )
}

function Designer({ frames, engine, etaDays, prepared, token, resume, onStartAgain }: {
  frames: Frame[]
  engine: EngineNumbers
  etaDays: number
  prepared: Prepared
  token: string
  /** the quote as it was before a reload: its frame, settings and price come back */
  resume: HcQuote | null
  onStartAgain: () => void
}) {
  const shapes = SHAPES.filter((s) => frames.some((f) => f.shape === s.shape))
  const resumedFrame = resume?.frame ? frames.find((f) => f.id === resume.frame!.id) : undefined
  const [frameId, setFrameId] = useState((resumedFrame ?? frames[0]).id)
  const frame = frames.find((f) => f.id === frameId) ?? frames[0]
  const [settings, setSettings] = useState<Settings>(() => resumedFrame && resume?.settings
    ? { ...engine.defaults, ...resume.settings }
    : { ...engine.defaults, orient: frame.orientations[0].orient })
  const orientation = frame.orientations.find((o) => o.orient === settings.orient) ?? frame.orientations[0]
  const spec: Spec = orientation
  const cells = useMemo(() => makeCells(prepared, settings, engine, spec), [prepared, settings, engine, spec])
  const stats = useMemo(() => cellStats(cells, spec), [cells, spec])
  const [estimate, setEstimate] = useState<{ price: string } | { problem: string } | null>(null)
  const [price, setPrice] = useState<Price>(() =>
    resumedFrame && resume && (resume.status === 'priced' || resume.status === 'ordered') && resume.final_price
      ? { state: 'priced', quote: resume }
      : { state: 'idle' })
  const [width, setWidth] = useState(0)
  const canvas = useRef<HTMLCanvasElement>(null)
  const drag = useRef<{ x: number; y: number; panx: number; pany: number } | null>(null)
  const alive = useRef(true)
  const pricing = price.state === 'pricing'

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  // the piece as set up now; a final price belongs to one piece only
  const pieceKey = `${frame.id}|${JSON.stringify(settings)}`
  const currentKey = useRef(pieceKey)
  currentKey.current = pieceKey
  const pricedKey = useRef<string | null>(price.state === 'priced' ? pieceKey : null)
  // an order placed for this piece: nothing may change it any more (the checkout shows Pay now)
  const ordered = price.state === 'priced' && price.quote.status === 'ordered'
  const locked = pricing || ordered

  // a price being worked out when the page was reloaded: follow it
  useEffect(() => {
    if (resumedFrame && resume?.status === 'pricing') void finalPrice()
    // only once, on arrival
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  useEffect(() => {
    if (pricedKey.current && pricedKey.current !== pieceKey) {
      pricedKey.current = null
      setPrice({ state: 'idle' })
    }
  }, [pieceKey])

  // the instant price, once the picture settles; the old one is not shown for the new picture
  useEffect(() => {
    const controller = new AbortController()
    setEstimate(null)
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

  // the stage's content width (its padding left out), again when the window changes
  useEffect(() => {
    const measure = () => {
      const stage = canvas.current?.parentElement
      if (!stage) return
      const style = window.getComputedStyle(stage)
      const inner = stage.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0)
      setWidth(inner > 0 ? inner : 480)
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [])

  // the live preview
  useEffect(() => {
    const el = canvas.current
    const ctx = el?.getContext('2d')
    if (!el || !ctx) return
    const [ow, oh] = spec.outer
    const scale = Math.min((width || 480) / ow, 560 / oh)
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    el.width = Math.round(ow * scale * dpr)
    el.height = Math.round(oh * scale * dpr)
    el.style.width = `${ow * scale}px`
    el.style.height = `${oh * scale}px`
    ctx.clearRect(0, 0, el.width, el.height)
    draw(ctx, cells, spec, el.width / ow, { seam: true })
  }, [cells, spec, width])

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
    if (locked) return
    drag.current = { x: e.clientX, y: e.clientY, panx: settings.panx, pany: settings.pany }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  function onPointerMove(e: React.PointerEvent<HTMLCanvasElement>) {
    const start = drag.current
    if (!start || locked) return
    const rect = e.currentTarget.getBoundingClientRect()
    const mmX = spec.outer[0] / (rect.width || 1)
    const mmY = spec.outer[1] / (rect.height || 1)
    const next = panBy(prepared, spec, settings, start, (e.clientX - start.x) * mmX, (e.clientY - start.y) * mmY)
    if (next.panx !== settings.panx || next.pany !== settings.pany) setSettings((s) => ({ ...s, ...next }))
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
      // a price still being worked out (the page lost track of it): follow it, do not ask again
      let quote: HcQuote = await honeycomb.get(token)
      if (quote.status !== 'pricing') {
        const asked = await honeycomb.price(token, { frame: frame.id, settings, lattice_mm2: stats.lattice_mm2,
          wall_mm: stats.wall_mm })
        const png = await previewPng()
        if (png) await upload(asked.preview_upload_url, png, 'image/png').catch(() => undefined) // kept with the order
        quote = asked
      }
      if (quote.status === 'pricing') {
        const done = await pollQuote(token, 'pricing', alive)
        if (!done) return
        quote = done
      }
      if (!alive.current) return
      if (currentKey.current !== key) {
        setPrice({ state: 'idle' }) // the piece changed meanwhile: this price is not for it
      } else if (quote.status === 'priced') {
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
          <fieldset disabled={locked}>
            <legend>Shape</legend>
            {shapes.map((s) => (
              <label key={s.shape} className="choice">
                <input type="radio" name="shape" checked={frame.shape === s.shape} onChange={() => pickShape(s.shape)} />
                {s.label}
              </label>
            ))}
          </fieldset>
        )}
        <fieldset disabled={locked}>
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
          <fieldset disabled={locked}>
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
        <fieldset className="sliders" disabled={locked}>
          <legend>The picture</legend>
          {SLIDERS.map(({ key, label, step, text }) => {
            const [low, high] = engine.limits[key] ?? [-1, 1]
            const value = settings[key] as number
            return (
              <label key={key}>
                {label}
                <input type="range" min={low} max={high} step={step} value={value} aria-valuetext={text(value)}
                  onChange={(e) => set(key, Number(e.target.value) as never)} />
              </label>
            )
          })}
          <button type="button" className="link-button"
            onClick={() => setSettings({ ...engine.defaults, orient: settings.orient })}>
            Reset the picture
          </button>
        </fieldset>
        <section aria-label="Price" className="honeycomb-price" aria-live="polite">
          {estimate === null ? (
            <p className="muted">Updating the price…</p>
          ) : 'price' in estimate ? (
            <p>
              About <strong>{formatPrice(estimate.price)}</strong> · ready to ship in about {etaDays} days
            </p>
          ) : (
            <p className="muted">{estimate.problem}</p>
          )}
          {price.state === 'idle' && (
            <button type="button" className="btn btn-primary" onClick={() => void finalPrice()}>
              Get the final price
            </button>
          )}
          {pricing && <p role="status">Working out the exact print time and filament… this takes a minute or two.</p>}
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
              {price.quote.needs_acceptance && !ordered ? (
                <>
                  <p className="muted">This is more than the estimate, because of the detail in your picture.</p>
                  <button type="button" className="btn btn-primary" onClick={() => void accept()}>
                    Accept {formatPrice(price.quote.final_price)}
                  </button>
                </>
              ) : (
                <CheckoutForm quoteToken={token} price={price.quote.final_price} productName="Honeycomb wall art"
                  sizeName={`${frame.name} ${SHAPES.find((s) => s.shape === frame.shape)?.label.toLowerCase() ?? ''}`}
                  onStartAgain={onStartAgain} clearSession={() => rememberHoneycombQuote(null)} />
              )}
            </div>
          )}
        </section>
        <button type="button" className="link-button" onClick={onStartAgain} disabled={pricing}>
          Use another photo
        </button>
      </div>
    </div>
  )
}
