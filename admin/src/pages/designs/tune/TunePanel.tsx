import { lazy, Suspense, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { api, formErrorMessage } from '../../../api/client'
import type { HoneycombDesign } from '../../../api/types'
import {
  buildArt, draw, panBy, type EngineNumbers, type Prepared, type Settings, type Spec,
} from '../../../../../web-shared/honeycomb/cells'
import { loadPrepared } from '../../../honeycomb/loadPrepared'
import { webglAvailable } from '../../../honeycomb/webgl'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'

// three.js loads only when 3D is chosen
const Preview3D = lazy(() => import('./Preview3D'))

type DesignStyle = 'honeycomb' | 'duo' | 'line'

/** A frame of one product, as the store's options give it: its drawing in each orientation it offers. */
interface OptionFrame {
  id: number
  name: string
  shape: 'rect' | 'hexagon' | 'circle'
  orientations: (Spec & { orient: 'portrait' | 'landscape' })[]
}

interface Options {
  frames: OptionFrame[]
  engine: EngineNumbers
}

type Slider = { key: keyof Settings; label: string; step: number; text: (v: number) => string }

const TONES: Slider[] = [
  { key: 'detail', label: 'Detail', step: 1, text: (v) => `${v} of 5` },
  { key: 'brightness', label: 'Brightness', step: 0.05, text: (v) => `${v > 0 ? '+' : ''}${v.toFixed(2)}` },
  { key: 'contrast', label: 'Contrast', step: 0.05, text: (v) => v.toFixed(2) },
]

/** Each product's own sliders, as the store's studio has them (#328, #310). */
const STYLE_SLIDERS: Record<DesignStyle, Slider[]> = {
  honeycomb: TONES,
  duo: [...TONES, { key: 'dark', label: 'Dark areas', step: 0.01, text: (v) => `${Math.round(v * 100)} %` }],
  line: [
    { key: 'lines', label: 'Lines', step: 0.02, text: (v) => `${Math.round(v * 100)} %` },
    { key: 'weight', label: 'Line weight', step: 0.05, text: (v) => `${v.toFixed(2)} mm` },
    { key: 'mesh', label: 'Mesh', step: 0.25, text: (v) => `${v.toFixed(2)} mm` },
  ],
}

const PLACING: Slider[] = [
  { key: 'zoom', label: 'Zoom', step: 0.05, text: (v) => `${v.toFixed(2)} times` },
  { key: 'panx', label: 'Sideways', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'left' : 'right'}` },
  { key: 'pany', label: 'Up or down', step: 0.05, text: (v) => `${Math.round(Math.abs(v) * 100)} % ${v < 0 ? 'up' : 'down'}` },
]

/** The keys each product keeps in a design's settings (the server drops the rest, and the frame and orientation). */
const KEPT: Record<DesignStyle, (keyof Settings)[]> = {
  honeycomb: ['detail', 'brightness', 'contrast', 'zoom', 'panx', 'pany'],
  duo: ['detail', 'brightness', 'contrast', 'dark', 'zoom', 'panx', 'pany'],
  line: ['lines', 'weight', 'mesh', 'zoom', 'panx', 'pany'],
}

const WALL = '#f6f5f1'

function styleOf(design: HoneycombDesign): DesignStyle {
  const s = design.settings?.style
  return s === 'duo' || s === 'line' ? s : 'honeycomb'
}

/** The piece drawn flat, as the store's studio draws it; drag to move the picture in its frame. */
function Preview2D({ art, spec, prepared, settings, onPan, canPan }: {
  art: ReturnType<typeof buildArt>
  spec: Spec
  prepared: Prepared
  settings: Settings
  onPan: (pan: { panx: number; pany: number }) => void
  canPan: boolean
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const drag = useRef<{ x: number; y: number; panx: number; pany: number } | null>(null)
  const [width, setWidth] = useState(600)

  useEffect(() => {
    const el = canvas.current?.parentElement
    if (!el || typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.round(entry.contentRect.width))))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  useEffect(() => {
    const el = canvas.current
    const ctx = el?.getContext('2d')
    if (!el || !ctx) return
    const [ow, oh] = spec.outer
    el.width = width
    el.height = Math.round((width * oh) / ow)
    ctx.fillStyle = WALL
    ctx.fillRect(0, 0, el.width, el.height)
    draw(ctx, art, spec, el.width / ow, { seam: true })
  }, [art, spec, width])

  function move(e: React.PointerEvent<HTMLCanvasElement>) {
    const start = drag.current
    if (!start || !canvas.current) return
    const rect = canvas.current.getBoundingClientRect()
    const mm = spec.outer[0] / (rect.width || 1)
    onPan(panBy(prepared, spec, settings, start, (e.clientX - start.x) * mm, (e.clientY - start.y) * mm))
  }

  return (
    <canvas ref={canvas} className="tune-2d" role="img" aria-label="2D preview of the piece"
      style={{ cursor: canPan ? 'grab' : 'default', touchAction: canPan ? 'none' : 'auto' }}
      onPointerDown={canPan ? (e) => {
        drag.current = { x: e.clientX, y: e.clientY, panx: settings.panx, pany: settings.pany }
        e.currentTarget.setPointerCapture?.(e.pointerId)
      } : undefined}
      onPointerMove={canPan ? move : undefined}
      onPointerUp={() => {
        drag.current = null
      }}
      onPointerCancel={() => {
        drag.current = null
      }}
      onLostPointerCapture={() => {
        drag.current = null
      }} />
  )
}

/**
 * Tune a ready-made honeycomb design as the store's studio tunes a photo (#368): its product, a frame to see it in,
 * the tone, line or dark-area settings, zoom and pan, with a live 2D or 3D preview from the shared engine. Save
 * writes the settings, which prices the design again in every frame.
 */
export default function TunePanel({ design, canChange, hasOwnPrices, hasStock, onSaved }: {
  design: HoneycombDesign
  canChange: boolean
  hasOwnPrices: boolean
  hasStock: boolean
  onSaved: (d: HoneycombDesign) => void
}) {
  const savedStyle = styleOf(design)
  const [style, setStyle] = useState<DesignStyle>(savedStyle)
  const [options, setOptions] = useState<Options | null>(null)
  const [prepared, setPrepared] = useState<Prepared | null>(null)
  const [problem, setProblem] = useState<unknown>(null)
  const [artProblem, setArtProblem] = useState<unknown>(null)
  const [frameId, setFrameId] = useState<number | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [mode, setMode] = useState<'2d' | '3d'>('2d')
  const [busy, setBusy] = useState(false)
  const [saveError, setSaveError] = useState<unknown>(null)
  const can3d = useMemo(() => webglAvailable(), [])
  // the saved settings the sliders start from (a poll that reads the design again must not reset them)
  const initial = useRef(design.settings as Partial<Settings>)

  // the product's frames and the engine numbers (the store's own answer), again when the product changes
  useEffect(() => {
    let live = true
    setOptions(null)
    setProblem(null)
    api.get<Options>('/store/honeycomb/options/', { query: { style } })
      .then((o) => {
        if (!live) return
        setOptions(o)
        setSettings((s) => ({ ...o.engine.defaults, ...(s ?? initial.current), orient: design.orient, style }))
      })
      .catch((err) => live && setProblem(err))
    return () => {
      live = false
    }
  }, [style, design.orient])

  // the prepared image, once: its link is signed again on every read of the design (the page polls while it is
  // priced), so the panel keeps the first and never downloads the same picture again
  const preparedUrl = useRef(design.prepared_url)
  const hasPrepared = Boolean(design.prepared_url)
  useEffect(() => {
    const url = preparedUrl.current ?? design.prepared_url
    if (!hasPrepared || !url) return
    preparedUrl.current = url
    const controller = new AbortController()
    loadPrepared(url, controller.signal).then(setPrepared).catch((err) => {
      if (!controller.signal.aborted) setArtProblem(err)
    })
    return () => controller.abort()
    // the link changes on every read; only whether there is one matters here
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasPrepared])

  const frames = useMemo(() => (options?.frames ?? []).filter((f) => f.orientations.some((o) => o.orient === design.orient)),
    [options, design.orient])
  const frame = frames.find((f) => f.id === frameId) ?? frames[0]
  const spec = frame?.orientations.find((o) => o.orient === design.orient) ?? null
  const drawn = useDeferredValue(settings)
  const art = useMemo(() => (prepared && drawn && spec && options ? buildArt(prepared, drawn, options.engine, spec) : null),
    [prepared, drawn, spec, options])
  const noInk = style !== 'honeycomb' && prepared !== null && !prepared.I

  const saved = useMemo(() => {
    const base = { ...(options?.engine.defaults ?? {}), ...(design.settings as Partial<Settings>) }
    return Object.fromEntries(KEPT[style].map((k) => [k, base[k]]))
  }, [options, design.settings, style])
  const current = settings ? Object.fromEntries(KEPT[style].map((k) => [k, settings[k]])) : saved
  const changed = style !== savedStyle || KEPT[style].some((k) => Number(current[k]) !== Number(saved[k]))

  async function save() {
    if (!settings) return
    if ((design.published || hasOwnPrices || hasStock) && !window.confirm(
      'New settings price the design again in every frame: it goes off sale until then, your own prices are '
      + 'cleared, and any stock products are unlinked (their stock stays). Go on?')) return
    setBusy(true)
    setSaveError(null)
    try {
      const body = { settings: { style, ...Object.fromEntries(KEPT[style].map((k) => [k, Number(settings[k])])) } }
      onSaved(await api.patch<HoneycombDesign>(`/honeycomb/designs/${design.id}/`, body))
    } catch (err) {
      setSaveError(err)
    } finally {
      setBusy(false)
    }
  }

  const set = (key: keyof Settings, value: number) => setSettings((s) => (s ? { ...s, [key]: value } : s))

  return (
    <section className="panel" aria-label="Tune">
      <h2>Tune</h2>
      <ErrorBanner message={problem ? formErrorMessage(problem) : null} />
      <div className="tune">
        <div className="tune-preview">
          <div className="segmented" role="group" aria-label="Preview">
            <button type="button" aria-pressed={mode === '2d'} onClick={() => setMode('2d')}>2D</button>
            <button type="button" aria-pressed={mode === '3d'} onClick={() => setMode('3d')}>3D</button>
          </div>
          {!design.prepared_url ? (
            <p className="muted">The preview appears once the artwork is prepared.</p>
          ) : artProblem ? (
            <p className="field-error" role="alert">{formErrorMessage(artProblem)}</p>
          ) : options && !spec ? (
            <p className="muted">No frame of this product offers the design&apos;s orientation: there is nothing to preview
              or price in it. Choose another product, or add a frame on the Frame sizes page.</p>
          ) : problem ? (
            <p className="muted">The frames could not be loaded.</p>
          ) : !art || !spec || !options || !prepared || !settings ? (
            <p role="status">Loading the preview…</p>
          ) : mode === '3d' ? (
            can3d ? (
              <Suspense fallback={<p role="status">Loading the 3D preview…</p>}>
                <Preview3D art={art} spec={spec} engine={options.engine} />
              </Suspense>
            ) : <p className="muted">This browser cannot draw 3D (WebGL). The 2D preview shows the piece.</p>
          ) : (
            <Preview2D art={art} spec={spec} prepared={prepared} settings={settings} canPan={canChange}
              onPan={(pan) => setSettings((s) => (s ? { ...s, ...pan } : s))} />
          )}
          {noInk && (
            <p className="field-error" role="note">This artwork was prepared before {style === 'line' ? 'line art' : 'black & white'} could
              be drawn: upload the art again.</p>
          )}
        </div>
        <div className="tune-controls">
          <label>
            Product
            <select value={style} disabled={!canChange || busy}
              onChange={(e) => {
                setStyle(e.target.value as DesignStyle)
                setFrameId(null)
              }}>
              <option value="honeycomb">Honeycomb (all black)</option>
              <option value="duo">Black &amp; white</option>
              <option value="line">Line art</option>
            </select>
          </label>
          <label>
            Frame
            <select value={frame?.id ?? ''} disabled={frames.length === 0}
              onChange={(e) => setFrameId(Number(e.target.value))}>
              {frames.length === 0 && <option value="">No frame of this product offers it</option>}
              {frames.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.shape})</option>)}
            </select>
          </label>
          {settings && options && canChange && [...STYLE_SLIDERS[style], ...PLACING].map(({ key, label, step, text }) => {
            const [low, high] = options.engine.limits[key] ?? [-1, 1]
            const value = Number(settings[key] ?? options.engine.defaults[key] ?? 0)
            const id = `tune-${key}`
            return (
              <div key={key} className="tune-row">
                <label htmlFor={id}>{label}</label>
                <input id={id} type="range" min={low} max={high} step={step} value={value} aria-valuetext={text(value)}
                  disabled={busy} onChange={(e) => set(key, Number(e.target.value))} />
                <span className="muted">{text(value)}</span>
              </div>
            )
          })}
          {canChange && settings && options && (
            <>
              <ErrorBanner message={saveError ? formErrorMessage(saveError, []) : null} />
              <div className="form-actions">
                <Button busy={busy} disabled={!changed || !spec} onClick={() => void save()}>Save settings</Button>
                <Button variant="secondary" disabled={busy}
                  onClick={() => setSettings({ ...options.engine.defaults, orient: design.orient, style })}>
                  Reset
                </Button>
              </div>
              <p className="muted">Saving prices the design again in every frame of this product.</p>
            </>
          )}
        </div>
      </div>
    </section>
  )
}

