import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { HoneycombStatus, HoneycombUnitDetail } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'

const POLL_MS = 3000
/** stop waiting for a rebuild after this long; the page can be reloaded */
const POLL_LIMIT = 100

/** The status steps staff can take from each status (docs/05 "honeycomb_unit"). */
const STEPS: Partial<Record<HoneycombStatus, { to: HoneycombStatus; label: string; secondary?: boolean }[]>> = {
  built: [{ to: 'printing', label: 'Start printing' }],
  printing: [
    { to: 'done', label: 'Mark done' },
    { to: 'built', label: 'Back to ready to print', secondary: true },
  ],
}

const SETTING_LABELS: Record<string, string> = {
  orient: 'Orientation', detail: 'Detail', brightness: 'Brightness', contrast: 'Contrast', zoom: 'Zoom',
  panx: 'Move left / right', pany: 'Move up / down',
}

/** When the unit's last build finished or failed (the worker stamps it), '' when never: a rebuild is done once it moves. */
const lastBuild = (u: HoneycombUnitDetail) => String(u.build_stats?.built_at ?? u.build_stats?.failed_at ?? '')

type FileName = 'photo' | 'prepared' | 'client_preview' | 'final_preview' | 'zip'

function Picture({ label, url }: { label: string; url: string | null }) {
  const [failed, setFailed] = useState<string | null>(null)
  if (!url) return <p className="muted">No {label.toLowerCase()}.</p>
  if (failed === url) return <p className="field-error">The {label.toLowerCase()} file is missing.</p>
  return <img className="unit-image" src={url} alt={label} onError={() => setFailed(url)} />
}

/** One honeycomb piece: the customer's picture, the print files, rebuild and the status steps. */
export default function HoneycombUnitPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const loaded = useApiData((signal) => api.get<HoneycombUnitDetail>(`/honeycomb/units/${id}/`, { signal }), [id])
  const [current, setCurrent] = useState<HoneycombUnitDetail | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  // while waiting for a rebuild: when the last build finished before it was asked for ('' for never)
  const [rebuilding, setRebuilding] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const u = current?.id === Number(id) ? current : loaded.data

  useEffect(() => {
    if (rebuilding === null) return
    let stopped = false
    let tries = 0
    const poll = async () => {
      try {
        const fresh = await api.get<HoneycombUnitDetail>(`/honeycomb/units/${id}/`)
        if (stopped) return
        tries += 1
        const finished = lastBuild(fresh) !== rebuilding
        // the worker leaves a unit alone that went printing, was cancelled or lost its photo meanwhile
        const leftAlone = !(fresh.status === 'awaiting_build' || fresh.status === 'built') || !!fresh.photo_deleted_at
        if (finished || leftAlone) {
          setCurrent(fresh)
          setRebuilding(null)
          setMessage(
            finished && !fresh.build_stats.error
              ? 'Rebuilt: the new parts are ready.'
              : finished
                ? ''
                : 'The rebuild was not used: the piece changed meanwhile.',
          )
        } else if (tries >= POLL_LIMIT) {
          setRebuilding(null)
          setMessage('The rebuild is taking long; reload the page later to see it.')
        } else {
          timer.current = setTimeout(poll, POLL_MS)
        }
      } catch (err) {
        if (!stopped) {
          setError(err)
          setRebuilding(null)
        }
      }
    }
    timer.current = setTimeout(poll, POLL_MS)
    return () => {
      stopped = true
      if (timer.current) clearTimeout(timer.current)
    }
  }, [rebuilding, id])

  if (loaded.loading && !u) return <Loading label="Loading the honeycomb unit" />
  if (!u) {
    return (
      <section>
        <PageHeader title="Honeycomb unit">
          <Link to="/honeycomb">Back to honeycomb</Link>
        </PageHeader>
        <ErrorBanner message={formErrorMessage(loaded.error)} onRetry={loaded.reload} />
      </section>
    )
  }
  const unit = u

  async function move(to: HoneycombStatus) {
    setBusy(true)
    setError(null)
    setMessage('')
    try {
      setCurrent(await api.post<HoneycombUnitDetail>(`/honeycomb/units/${unit.id}/status/`, { status: to }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function rebuild() {
    setBusy(true)
    setError(null)
    setMessage('')
    try {
      const queued = await api.post<HoneycombUnitDetail>(`/honeycomb/units/${unit.id}/rebuild/`, {})
      setCurrent(queued)
      setRebuilding(lastBuild(queued))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  // the page's links last only minutes: ask for a fresh one when staff actually download
  // an image opens in a new tab (storage serves it inline); zip and .3mf files download
  async function download(pick: (fresh: HoneycombUnitDetail) => string | null | undefined, inTab = false) {
    setError(null)
    setMessage('')
    try {
      const fresh = await api.get<HoneycombUnitDetail>(`/honeycomb/units/${unit.id}/`)
      const url = pick(fresh)
      if (url && inTab) window.open(url, '_blank', 'noopener')
      else if (url) window.location.assign(url)
      else setMessage('That file is no longer available.')
    } catch (err) {
      setError(err)
    }
  }
  const file = (name: FileName) => (fresh: HoneycombUnitDetail) => fresh.files[name]

  const mayChange = can(user, PERM.changeHoneycomb)
  const photoGone = !!unit.photo_deleted_at
  // a piece that went on a plate is printed and checked through batches from then on
  const inBatch = !!unit.batch
  // a plate that is printing keeps its files; a planned one takes the rebuilt ones (the server checks for runs)
  const printing = unit.batch?.status === 'in_progress'
  const canRebuild =
    mayChange && !photoGone && !printing && (unit.status === 'awaiting_build' || unit.status === 'built')
  const stats = unit.build_stats ?? {}
  const parts = Object.entries(stats.parts ?? {})
  const settings = Object.entries(unit.settings ?? {})
  const outer = unit.frame.outer_mm

  return (
    <section>
      <PageHeader title={unit.unit_code}>
        <Link to="/honeycomb">Back to honeycomb</Link>
      </PageHeader>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div className="panel">
        <dl className="facts">
          <dt>Status</dt>
          <dd>
            <StatusBadge status={unit.status} />
          </dd>
          <dt>Order</dt>
          <dd>
            {can(user, PERM.viewOrders) ? (
              <Link to={`/orders/${unit.order.id}`}>{unit.order.order_no}</Link>
            ) : (
              unit.order.order_no
            )}{' '}
            <span className="muted">({unit.order.status.replace(/_/g, ' ')})</span>
          </dd>
          <dt>Frame</dt>
          <dd>
            {[unit.frame.name, unit.frame.shape, unit.frame.orient].filter(Boolean).join(', ') || '—'}
            {outer && ` · ${Math.round(outer[0])} × ${Math.round(outer[1])} mm`}
          </dd>
          {unit.legacy_number && (
            <>
              <dt>Old number</dt>
              <dd>{unit.legacy_number}</dd>
            </>
          )}
          <dt>Batch</dt>
          <dd>
            {unit.batch ? (
              <>
                {can(user, PERM.viewBatches) ? (
                  <Link to={`/batches/${unit.batch.id}`}>{unit.batch.batch_no}</Link>
                ) : (
                  unit.batch.batch_no
                )}{' '}
                <span className="muted">({unit.batch.status.replace(/_/g, ' ')})</span>
              </>
            ) : (
              'Not in a batch'
            )}
          </dd>
          <dt>Added</dt>
          <dd>{formatDateTime(unit.created_at)}</dd>
        </dl>
        {inBatch && <p className="muted">This piece moves with its batches: start and finish it there.</p>}
        {mayChange && !inBatch && (STEPS[unit.status] ?? []).length > 0 && (
          <div className="action-row">
            {(STEPS[unit.status] ?? []).map((step) => (
              <Button
                key={step.to}
                variant={step.secondary ? 'secondary' : undefined}
                disabled={busy || rebuilding !== null}
                onClick={() => void move(step.to)}
              >
                {step.label}
              </Button>
            ))}
          </div>
        )}
      </div>

      <div className="unit-images">
        <section className="panel" aria-label="Customer photo">
          <h2>Photo</h2>
          {photoGone ? (
            <p className="muted">Deleted on {formatDateTime(unit.photo_deleted_at)}, after the return window.</p>
          ) : (
            <Picture label="Photo" url={unit.files.photo} />
          )}
        </section>
        <section className="panel" aria-label="Customer preview">
          <h2>Customer preview</h2>
          <p className="muted">What the customer saw when ordering.</p>
          <Picture label="Customer preview" url={unit.files.client_preview} />
        </section>
        <section className="panel" aria-label="Print preview">
          <h2>Print preview</h2>
          <p className="muted">Drawn from the built parts.</p>
          <Picture label="Print preview" url={unit.files.final_preview} />
        </section>
      </div>

      {settings.length > 0 && (
        <section className="panel" aria-label="Settings">
          <h2>Settings</h2>
          <dl className="facts">
            {settings.map(([key, value]) => (
              <div key={key}>
                <dt>{SETTING_LABELS[key] ?? key}</dt>
                <dd>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      <section className="panel" aria-label="Print files">
        <h2>Print files</h2>
        {stats.error && <p className="field-error">The last build failed: {stats.error}</p>}
        {parts.length > 0 && (
          <table className="table">
            <caption className="visually-hidden">Parts</caption>
            <thead>
              <tr>
                <th>Part</th>
                <th>Size (mm)</th>
                <th>PLA</th>
                <th>Closed</th>
              </tr>
            </thead>
            <tbody>
              {parts.map(([name, part]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td>{part.bbox_mm.map((v) => Math.round(v)).join(' × ')}</td>
                  <td>{part.grams_pla} g</td>
                  <td>{part.watertight ? 'Yes' : 'No'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {stats.stand_mm ? (
          <p>Desk piece: stands in its printed stand ({stats.stand_mm[0]} × {stats.stand_mm[1]} mm), no keyholes.</p>
        ) : typeof stats.keyholes === 'number' && (
          <p>
            {stats.keyholes === 2
              ? `Two keyholes, hang on two screws ${stats.keyhole_spacing_mm} mm apart.`
              : stats.keyholes === 1
                ? 'One keyhole, hang on one screw.'
                : 'No keyholes.'}
          </p>
        )}
        {photoGone ? (
          <p className="muted">The print files were deleted with the photo.</p>
        ) : (
          <ul className="plain-list">
            <li>
              {unit.files.zip ? (
                <button type="button" className="link-button" onClick={() => void download(file('zip'))}>
                  Download the STL zip
                </button>
              ) : (
                <span className="muted">No STL zip yet.</span>
              )}
            </li>
            {unit.files.sliced.map((s) => (
              <li key={s.part}>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => void download((fresh) => fresh.files.sliced.find((x) => x.part === s.part)?.url)}
                >
                  Download sliced {s.part.replace(/\.stl$/i, '')} (.3mf)
                </button>
              </li>
            ))}
            {unit.files.prepared && (
              <li>
                <button type="button" className="link-button" onClick={() => void download(file('prepared'), true)}>
                  Open the prepared image
                </button>
              </li>
            )}
          </ul>
        )}
        {unit.slice_profiles.length > 0 && (
          <p className="muted">Sliced with {unit.slice_profiles.map((p) => `${p.name} v${p.number}`).join(', ')}.</p>
        )}
        {canRebuild && (
          <>
            <Button
              variant="secondary"
              busy={busy || rebuilding !== null}
              disabled={busy || rebuilding !== null}
              onClick={() => void rebuild()}
            >
              {rebuilding !== null ? 'Rebuilding…' : 'Rebuild STL'}
            </Button>
            <p className="muted">
              Builds the parts again from the customer&apos;s picture. The sliced files are dropped: slice the new
              parts in Bambu Studio.
            </p>
          </>
        )}
        {rebuilding !== null && <p role="status">Building the parts; this takes a minute or so.</p>}
      </section>
    </section>
  )
}
