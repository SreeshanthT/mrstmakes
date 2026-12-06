import { useId, type ReactNode } from 'react'
import type { Frame } from '../../api/honeycomb'

/**
 * The honeycomb page's layout, as in the old honeycomb app: the white-wall preview on the left (sticky on a
 * desktop), the numbered steps on the right, stacked on a phone.
 */
export function Studio({ wall, hint, children }: { wall: ReactNode; hint: ReactNode; children: ReactNode }) {
  return (
    <section className="hc-studio">
      <div className="hc-stage-col">
        <div className="hc-wall">{wall}</div>
        <p className="hc-hint">{hint}</p>
      </div>
      <div className="hc-ctrl-col">{children}</div>
    </section>
  )
}

/** One numbered step. A disabled step is dimmed and says so to screen readers. */
export function Card({ n, title, disabled = false, children }: {
  n: number
  title: string
  disabled?: boolean
  children?: ReactNode
}) {
  const id = useId()
  return (
    <section className="hc-card" aria-labelledby={id} aria-disabled={disabled || undefined}>
      <h2 id={id}>
        <span className="hc-n" aria-hidden="true">{n}</span>
        {title}
      </h2>
      {children}
    </section>
  )
}

/** The empty wall before a photo: three hexagons and a line, or what is happening. */
export function EmptyWall({ busy }: { busy: string | null }) {
  return (
    <>
      <div className="hc-empty">
        <svg viewBox="0 0 120 104" aria-hidden="true">
          <g fill="none" stroke="currentColor" strokeWidth="3">
            <path d="M30 2h30l15 26-15 26H30L15 28z" />
            <path d="M75 28h30l15 26-15 26H75L60 54z" />
            <path d="M30 54h30l15 26-15 26H30L15 80z" />
          </g>
        </svg>
        <p>Your preview appears here</p>
      </div>
      <Busy text={busy} />
    </>
  )
}

/** The overlay on the wall while the photo is sent, cut out or loaded. */
export function Busy({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <div className="hc-busy" aria-hidden="true">
      <span className="hc-spin" />
      <span>{text}</span>
    </div>
  )
}

/** The small outline drawn on each shape button. */
export function ShapeIcon({ shape }: { shape: Frame['shape'] }) {
  return (
    <svg viewBox="0 0 26 26" aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth="2">
        {shape === 'rect' && <rect x="5" y="3" width="16" height="20" rx="1.5" />}
        {shape === 'hexagon' && <path d="M13 2.5l9 5.2v10.6l-9 5.2-9-5.2V7.7z" />}
        {shape === 'circle' && <ellipse cx="13" cy="13" rx="8.5" ry="10" />}
      </g>
    </svg>
  )
}

/** "One solid piece / Hangs on two nails / Your wall is the white", under the studio. */
export function HowItIsMade() {
  return (
    <section className="hc-how" aria-label="How it is made">
      <div>
        <h3>One solid piece</h3>
        <p>Frame and honeycomb are printed as a single black part. Every cell is connected, so it&apos;s strong and light.</p>
      </div>
      <div>
        <h3>Hangs on two nails</h3>
        <p>Hidden keyholes on the back. It sits a few millimetres off the wall for a soft shadow.</p>
      </div>
      <div>
        <h3>Your wall is the white</h3>
        <p>No board or glass. The light parts of your face are your own wall showing through.</p>
      </div>
    </section>
  )
}
