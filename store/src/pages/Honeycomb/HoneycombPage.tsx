import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { honeycomb, type Frame, type HcQuote, type HcStatus } from '../../api/honeycomb'
import { upload } from '../../api/quotes'
import { formatPrice } from '../../format'
import {
  buildArt, cellStats, draw, drawStand, lineStats, panBy, standDrop, type EngineNumbers, type Prepared, type Settings,
  type Spec,
} from '../../../../web-shared/honeycomb/cells'
import { canvasPng, loadPrepared } from '../../honeycomb/loadPrepared'
import { rememberHoneycombQuote, savedHoneycombQuote } from '../../honeycomb/session'
import Link from '../../Link'
import { replacePath, type HoneycombStyle } from '../../navigate'
import { useApi } from '../../useApi'
import CheckoutForm from '../Checkout/CheckoutForm'
import './honeycomb.css'
import PhotoUpload, { POLL_MS } from './PhotoUpload'
import { PRODUCTS } from './products'
import { Busy, Card, EmptyWall, HowItIsMade, ShapeIcon, Studio } from './Studio'
import AddToCart, { StandCard } from '../Cart/AddToCart'

const SHAPES: { shape: Frame['shape']; label: string }[] = [
  { shape: 'rect', label: 'Rectangle' },
  { shape: 'hexagon', label: 'Hexagon' },
  { shape: 'circle', label: 'Circle / oval' },
]
export const ESTIMATE_DEBOUNCE_MS = 400
/** the product asked for when a piece in progress took the visitor to its own product instead */
const MOVED_KEY = 'msm.store.honeycomb.asked'
const POLL_ERRORS = 5 // a phone losing the network for a moment must not lose a price being worked out
const WALL = '#f6f5f1'

type Price =
  | { state: 'idle' }
  | { state: 'pricing' }
  | { state: 'priced'; quote: HcQuote }
  | { state: 'problem'; message: string }

type Slider = { key: keyof Settings; label: string; step: number; text: (v: number) => string; ends?: [string, string] }

const TONES: Slider[] = [
  { key: 'detail', label: 'Detail', step: 1, text: (v) => `Detail ${v} of 5`, ends: ['Bolder', 'Finer'] },
  { key: 'brightness', label: 'Brightness', step: 0.05, text: (v) => `Brightness ${v > 0 ? '+' : ''}${v.toFixed(2)}` },
  { key: 'contrast', label: 'Contrast', step: 0.05, text: (v) => `Contrast ${v.toFixed(2)}` },
]

/** The picture's own sliders: the honeycomb's tones; black & white's tones and dark areas (#328); line art's
 * strokes and mesh (#310). */
const STYLE_SLIDERS: Record<HoneycombStyle, Slider[]> = {
  honeycomb: TONES,
  duo: [
    ...TONES,
    { key: 'dark', label: 'Dark areas', step: 0.01, text: (v) => `Dark areas ${Math.round(v * 100)} %`,
      ends: ['Less', 'More'] },
  ],
  line: [
    { key: 'lines', label: 'Lines', step: 0.02, text: (v) => `Lines ${Math.round(v * 100)} %`, ends: ['Fewer', 'More'] },
    { key: 'weight', label: 'Line weight', step: 0.05, text: (v) => `Line weight ${v.toFixed(2)} mm`,
      ends: ['Thin', 'Bold'] },
    { key: 'mesh', label: 'Mesh', step: 0.25, text: (v) => `Mesh cells ${v.toFixed(2)} mm`, ends: ['Fine', 'Open'] },
  ],
}

const SLIDERS: Slider[] = [
  { key: 'zoom', label: 'Zoom', step: 0.05, text: (v) => `Zoom ${v.toFixed(2)} times` },
  { key: 'panx', label: 'Sideways', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'left' : 'right'}` },
  { key: 'pany', label: 'Up or down', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'up' : 'down'}` },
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
 * One honeycomb product's studio (#328): upload a portrait, pick the frame, adjust the picture on a live preview
 * with an instant price, then get the exact price from the real print (docs/honeycomb.md "Customer flow").
 */
export default function HoneycombPage({ tabs = null, style }: { tabs?: ReactNode; style: HoneycombStyle }) {
  const product = PRODUCTS[style]
  const { data, error, loading, reload } = useApi((signal) => honeycomb.options(style, signal))
  // the product the visitor asked for, when their piece in progress brought them here instead
  const [asked] = useState<HoneycombStyle | null>(() => {
    const value = window.sessionStorage.getItem(MOVED_KEY) as HoneycombStyle | null
    window.sessionStorage.removeItem(MOVED_KEY)
    return value && value in PRODUCTS && value !== style ? value : null
  })
  const [token, setToken] = useState<string | null>(null)
  const [prepared, setPrepared] = useState<Prepared | null>(null)
  const [opening, setOpening] = useState<'loading' | { problem: string } | null>(null)
  // a quote from before a reload: where it was (frame, settings, its price, an order not paid yet)
  const [resume, setResume] = useState<HcQuote | null>(null)
  const [uploadBusy, setUploadBusy] = useState<string | null>(null)
  const [designLocked, setDesignLocked] = useState(false)
  // card 1 is drawn anew when the designer opens: the tick is kept here so it survives
  const [consent, setConsent] = useState(false)

  useEffect(() => {
    const saved = savedHoneycombQuote()
    if (saved) void open(saved, undefined, true)
    // only once, on arrival
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function open(quoteToken: string, url?: string, resuming = false) {
    setUploadBusy(null) // card 1 is drawn again under the designer: its last word must not stay on the wall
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
        // a piece already priced as another product goes back to that product's page
        const theirs = quote.settings ? (quote.settings.style ?? 'honeycomb') : null
        if (resuming && theirs && theirs !== style && (quote.status === 'priced' || quote.status === 'ordered'
          || quote.status === 'pricing')) {
          // say why on the page it opens: the product asked for is one "Start again" away
          window.sessionStorage.setItem(MOVED_KEY, style)
          replacePath(`/photo/honeycomb/${theirs}`)
          return
        }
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

  const busy = uploadBusy ?? (opening === 'loading' ? 'Loading your picture…' : null)
  const openingProblem = token && opening && opening !== 'loading' ? opening.problem : null

  const uploadCard = openingProblem && token ? (
    <Card n={1} title="Upload a photo">
      <div className="hc-problem" role="alert">
        <p>{openingProblem}</p>
        <div className="hc-inline">
          <button type="button" className="hc-btn hc-primary" onClick={() => void open(token)}>
            Try again
          </button>
          <button type="button" className="hc-btn hc-ghost" onClick={startAgain}>
            Use another photo
          </button>
        </div>
      </div>
    </Card>
  ) : (
    <PhotoUpload onReady={(t, url) => void open(t, url)} onBusy={setUploadBusy} hasPicture={!!prepared}
      locked={designLocked} consent={consent} onConsent={setConsent} />
  )

  return (
    <div className="hc">
      <section className="hc-hero">
        <p className="eyebrow">Honeycomb portrait</p>
        <h1>{product.name}</h1>
        <p className="hc-lede">{product.lede} Adjust it until you love it, then see the exact price and order.</p>
        <p className="hc-inline">
          <Link href="/photo/honeycomb" className="hc-back">All honeycomb portraits</Link>
          <Link href={`/designs/honeycomb?style=${style}`} className="hc-back">Or pick a ready-made design</Link>
        </p>
        {asked && (
          <p className="hc-continue" role="status">
            You have a {product.name.toLowerCase()} piece in progress, so it opened here.{' '}
            <button type="button" className="link-button" onClick={() => {
              rememberHoneycombQuote(null) // the piece stays priced on our side; this tab starts a new one
              replacePath(`/photo/honeycomb/${asked}`)
            }}>
              Make a {PRODUCTS[asked].name.toLowerCase()} instead
            </button>
          </p>
        )}
        {tabs}
      </section>
      {error ? (
        <div className="hc-problem" role="alert">
          <p>{errorMessage(error)}</p>
          <button type="button" className="hc-btn" onClick={reload}>
            Try again
          </button>
        </div>
      ) : loading && !data ? (
        <p role="status" className="hc-hint">Loading frames…</p>
      ) : data && data.frames.length === 0 ? (
        <p className="hc-lede">New frames are coming soon. Please check back.</p>
      ) : data && prepared && token ? (
        <Designer style={style} frames={data.frames} engine={data.engine} etaDays={data.eta_days} prepared={prepared}
          token={token}
          resume={resume} onStartAgain={startAgain} uploadCard={uploadCard} busy={busy}
          onLockedChange={setDesignLocked} />
      ) : data ? (
        <Studio wall={<EmptyWall busy={busy} />}
          hint={`${product.where} Drag the picture to move your face in the frame.`}>
          {uploadCard}
          <Card n={2} title="Make it yours" disabled>
            <p className="hc-meta">Choose a shape, size and orientation, and adjust the picture once your photo is in.</p>
          </Card>
          <Card n={3} title="Price and order" disabled>
            <p className="hc-meta">See the price as you go, then the exact price before you order.</p>
          </Card>
        </Studio>
      ) : null}
      <HowItIsMade points={product.how} />
    </div>
  )
}

function Designer({ style, frames, engine, etaDays, prepared, token, resume, onStartAgain, uploadCard, busy,
  onLockedChange }: {
  /** the product: fixed on its page (#328) */
  style: HoneycombStyle
  frames: Frame[]
  engine: EngineNumbers
  etaDays: number
  prepared: Prepared
  token: string
  /** the quote as it was before a reload: its frame, settings and price come back */
  resume: HcQuote | null
  onStartAgain: () => void
  /** card 1, drawn above this piece's steps */
  uploadCard: React.ReactNode
  /** what card 1 is doing (a new photo on its way), shown over the wall */
  busy: string | null
  /** pricing or ordered: card 1 must not take a new photo */
  onLockedChange: (locked: boolean) => void
}) {
  const shapes = SHAPES.filter((s) => frames.some((f) => f.shape === s.shape))
  const resumedFrame = resume?.frame ? frames.find((f) => f.id === resume.frame!.id) : undefined
  const [frameId, setFrameId] = useState((resumedFrame ?? frames[0]).id)
  const frame = frames.find((f) => f.id === frameId) ?? frames[0]
  const [settings, setSettings] = useState<Settings>(() => resumedFrame && resume?.settings
    ? { ...engine.defaults, ...resume.settings, style }
    : { ...engine.defaults, orient: frame.orientations[0].orient, style })
  const orientation = frame.orientations.find((o) => o.orient === settings.orient) ?? frame.orientations[0]
  const spec: Spec = orientation
  // the desk stand that fits this frame and orientation, while in stock (#340); drawn and ordered only if ticked
  const standOffer = frame.stands?.[orientation.orient] ?? null
  const [standOn, setStandOn] = useState(false)
  const withStand = Boolean(standOn && standOffer)
  // line art and black & white need the photo's ink (prepared since #308; older photos are upgraded on the server)
  const noInk = style !== 'honeycomb' && !prepared.I
  const shown = useMemo(() => ({ ...settings, style }), [settings, style])
  // the preview follows a drag or a slider without redrawing every step in between (line art is heavy)
  const drawn = useDeferredValue(shown)
  const art = useMemo(() => buildArt(prepared, drawn, engine, spec), [prepared, drawn, engine, spec])
  const stats = useMemo(() => cellStats(art.cells, spec), [art, spec])
  const black = useMemo(() => (art.style === 'line' ? lineStats(art.mask, spec).black_mm2 : null), [art, spec])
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
  const pieceKey = `${frame.id}|${JSON.stringify(shown)}`
  const currentKey = useRef(pieceKey)
  currentKey.current = pieceKey
  const pricedKey = useRef<string | null>(price.state === 'priced' ? pieceKey : null)
  // an order placed for this piece: nothing may change it any more (the checkout shows Pay now)
  const ordered = price.state === 'priced' && price.quote.status === 'ordered'
  // placed in this tab by the checkout, or ordered before: no stand is offered for it any more (#340)
  const [placedHere, setPlacedHere] = useState(false)
  const done = ordered || placedHere
  const markPlaced = useCallback(() => setPlacedHere(true), [])
  // the piece and its stand already in the cart (per quote and stand), so they are not added twice
  const [inCart, setInCart] = useState<string | null>(null)
  const locked = pricing || ordered
  useEffect(() => onLockedChange(locked), [locked, onLockedChange])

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
    if (noInk) return () => controller.abort()
    const timer = setTimeout(() => {
      honeycomb
        .estimate(black !== null
          ? { frame: frame.id, orient: orientation.orient, style: 'line', mesh: shown.mesh, black_mm2: black }
          : { frame: frame.id, orient: orientation.orient, style, lattice_mm2: stats.lattice_mm2,
            wall_mm: stats.wall_mm },
        controller.signal)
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
  }, [frame.id, orientation.orient, stats.lattice_mm2, stats.wall_mm, black, shown.mesh, style, noInk])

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
    const [ow, ohFrame] = spec.outer
    // with the desk stand ticked, the preview shows it below the frame (#340)
    const oh = ohFrame + (withStand ? standDrop(engine) : 0)
    const scale = Math.min((width || 480) / ow, 560 / oh)
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    el.width = Math.round(ow * scale * dpr)
    el.height = Math.round(oh * scale * dpr)
    el.style.width = `${ow * scale}px`
    el.style.height = `${oh * scale}px`
    ctx.clearRect(0, 0, el.width, el.height)
    draw(ctx, art, spec, el.width / ow, { seam: true })
    if (withStand) drawStand(ctx, spec, engine, el.width / ow)
  }, [art, spec, width, withStand, engine])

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
    // the canvas is taller than the frame by the stand when it is shown
    const mmY = (spec.outer[1] + (withStand ? standDrop(engine) : 0)) / (rect.height || 1)
    const next = panBy(prepared, spec, settings, start, (e.clientX - start.x) * mmX, (e.clientY - start.y) * mmY)
    if (next.panx !== settings.panx || next.pany !== settings.pany) setSettings((s) => ({ ...s, ...next }))
  }

  async function previewPng(): Promise<Blob | null> {
    const [ow, ohFrame] = spec.outer
    const oh = ohFrame  // the piece alone: the stand is its own product (#340)
    const out = document.createElement('canvas')
    out.width = Math.round(ow * 4)
    out.height = Math.round(oh * 4)
    const ctx = out.getContext('2d')
    if (!ctx) return null
    ctx.fillStyle = WALL
    ctx.fillRect(0, 0, out.width, out.height)
    draw(ctx, art, spec, out.width / ow)
    return canvasPng(out)
  }

  async function finalPrice() {
    const key = pieceKey
    setPrice({ state: 'pricing' })
    try {
      // a price still being worked out (the page lost track of it): follow it, do not ask again
      let quote: HcQuote = await honeycomb.get(token)
      if (quote.status !== 'pricing') {
        const asked = await honeycomb.price(token, black !== null
          ? { frame: frame.id, settings: shown, black_mm2: black }
          : { frame: frame.id, settings: shown, lattice_mm2: stats.lattice_mm2, wall_mm: stats.wall_mm })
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
  const fromOf = (f: Frame) => f.from_price
  const meta = `${Math.round(ow)} × ${Math.round(oh)} mm · ` +
    (style === 'line' ? 'two colours: black lines on white'
      : style === 'duo' ? 'two colours: black and white'
        : `${stats.cells.toLocaleString('en-IN')} cells`) +
    (spec.panels === 2 ? ' · printed in two panels' : '')
  // the hint under the preview follows what it shows (#341)
  const where = withStand ? 'Shown on its desk stand.' : PRODUCTS[style].where
  return (
    <Studio
      wall={
        <>
          <canvas ref={canvas} className="hc-canvas" aria-label="Preview of your honeycomb wall art"
            onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={() => (drag.current = null)}
            onPointerCancel={() => (drag.current = null)} />
          <Busy text={busy} />
        </>
      }
      hint={spec.panels === 2
        ? `${where} Printed in two panels, joined at the back. Drag the picture to move your face.`
        : `${where} Drag the picture to move your face in the frame.`}
    >
      {uploadCard}
      <Card n={2} title="Make it yours">
        {shapes.length > 1 && (
          <div className="hc-pick" role="radiogroup" aria-label="Frame shape">
            {shapes.map((sh) => (
              <button key={sh.shape} type="button" role="radio" className="hc-shp" disabled={locked}
                aria-checked={frame.shape === sh.shape} onClick={() => pickShape(sh.shape)}>
                <ShapeIcon shape={sh.shape} />
                {sh.label}
              </button>
            ))}
          </div>
        )}
        <div className="hc-sizes" role="radiogroup" aria-label="Size">
          {sizes.map((f) => {
            const o = f.orientations.find((x) => x.orient === settings.orient) ?? f.orientations[0]
            return (
              <button key={f.id} type="button" role="radio" className="hc-size" disabled={locked}
                aria-checked={f.id === frame.id} onClick={() => pickFrame(f)}
                aria-label={`${f.name} · ${Math.round(o.outer_mm[0])} × ${Math.round(o.outer_mm[1])} mm` +
                  (o.panels === 2 ? ' · 2 panels' : '') + (fromOf(f) ? ` · from ${formatPrice(fromOf(f)!)}` : '')}>
                <b>{f.name}</b>
                <span>{Math.round(o.outer_mm[0])} × {Math.round(o.outer_mm[1])} mm</span>
                {o.panels === 2 && <span>2 panels</span>}
                {fromOf(f) && <em>from {formatPrice(fromOf(f)!)}</em>}
              </button>
            )
          })}
        </div>
        {frame.orientations.length > 1 && (
          <div className="hc-orient" role="radiogroup" aria-label="Orientation">
            {frame.orientations.map((o) => (
              <button key={o.orient} type="button" role="radio" className="hc-ori" disabled={locked}
                aria-checked={settings.orient === o.orient} onClick={() => set('orient', o.orient)}>
                {o.orient === 'portrait' ? (
                  <svg viewBox="0 0 20 24" aria-hidden="true"><rect x="2" y="2" width="16" height="20" rx="1.5" /></svg>
                ) : (
                  <svg viewBox="0 0 24 20" aria-hidden="true"><rect x="2" y="2" width="20" height="16" rx="1.5" /></svg>
                )}
                {o.orient === 'portrait' ? 'Portrait' : 'Landscape'}
              </button>
            ))}
          </div>
        )}
        {noInk && (
          <p className="hc-meta hc-style-note" role="note">
            Upload your photo again to use {style === 'line' ? 'line art' : 'black & white'}: this one was prepared
            before it could be drawn that way.
          </p>
        )}
        {[...STYLE_SLIDERS[style], ...SLIDERS].map(({ key, label, step, text, ends }) => {
          const [low, high] = engine.limits[key] ?? [-1, 1]
          const value = (settings[key] ?? engine.defaults[key]) as number
          const id = `hc-${key}`
          const input = (
            <input id={id} type="range" min={low} max={high} step={step} value={value} aria-valuetext={text(value)}
              disabled={locked} onChange={(e) => set(key, Number(e.target.value) as never)} />
          )
          return (
            <div key={key} className="hc-row">
              <label htmlFor={id}>{label}</label>
              {ends ? (
                <div className="hc-rng"><span>{ends[0]}</span>{input}<span>{ends[1]}</span></div>
              ) : input}
            </div>
          )
        })}
        <div className="hc-inline">
          <button type="button" className="hc-btn hc-ghost" disabled={locked}
            onClick={() => setSettings({ ...engine.defaults, orient: settings.orient, style })}>
            Reset adjustments
          </button>
          <span className="hc-meta">{meta}</span>
        </div>
      </Card>
      <Card n={3} title="Price and order">
        {/* chosen before the checkout (#340): the order is the piece alone, or the piece and the stand via the cart */}
        {standOffer && !done && <StandCard offer={standOffer} checked={standOn} onChange={setStandOn} />}
        <div className="hc-price" aria-live="polite">
          {estimate === null ? (
            <p className="hc-meta">Updating the price…</p>
          ) : 'price' in estimate ? (
            <p>
              About <strong>{formatPrice(estimate.price)}</strong>
              <span className="hc-meta"> · ready to ship in about {etaDays} days</span>
            </p>
          ) : (
            <p className="hc-meta">{estimate.problem}</p>
          )}
        </div>
        {price.state === 'idle' && (
          <button type="button" className="hc-btn hc-primary hc-wide" disabled={noInk} onClick={() => void finalPrice()}>
            Get the final price
          </button>
        )}
        {pricing && (
          <p role="status" className="hc-working">
            <span className="hc-spin" aria-hidden="true" />
            Working out the exact print time and filament… this takes a minute or two.
          </p>
        )}
        {price.state === 'problem' && (
          <>
            <p className="hc-err" role="alert">
              {price.message}
            </p>
            <button type="button" className="hc-btn hc-wide" onClick={() => void finalPrice()}>
              Try again
            </button>
          </>
        )}
        {price.state === 'priced' && price.quote.final_price && (
          <div role="status" className="hc-final">
            <p>
              Final price: <strong>{formatPrice(price.quote.final_price)}</strong>
            </p>
            {price.quote.needs_acceptance && !ordered ? (
              <>
                <p className="hc-meta">This is more than the estimate, because of the detail in your picture.</p>
                <button type="button" className="hc-btn hc-primary hc-wide" onClick={() => void accept()}>
                  Accept {formatPrice(price.quote.final_price)}
                </button>
              </>
            ) : withStand && standOffer && !done ? (
              // the piece and its stand: two lines, ordered together through the cart (#340)
              <AddToCart lines={[{ quote: token }, { product: standOffer.sku, qty: 1 }]}
                label="Add the piece and the desk stand to the cart"
                added={inCart === `${token}:${standOffer.sku}`}
                onAdded={() => setInCart(`${token}:${standOffer.sku}`)} />
            ) : (
              <CheckoutForm quoteToken={token} price={price.quote.final_price} productName={PRODUCTS[style].productName}
                sizeName={`${frame.name} ${SHAPES.find((sh) => sh.shape === frame.shape)?.label.toLowerCase() ?? ''}`}
                onStartAgain={onStartAgain} clearSession={() => rememberHoneycombQuote(null)}
                onPlaced={markPlaced} />
            )}
          </div>
        )}
        <p className="hc-fine">Nothing is printed until your order is paid. We message you on WhatsApp if anything needs a look.</p>
      </Card>
    </Studio>
  )
}
