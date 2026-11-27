import type { LiveStatus, Printer } from '../../api/types'
import { formatDateTime, minutesLabel } from '../../format'

const STATE_LABELS: Record<string, string> = {
  idle: 'Idle', preparing: 'Preparing', printing: 'Printing', paused: 'Paused', finished: 'Finished',
  failed: 'Failed', unknown: 'Unknown',
}

/** Online state and what the printer is doing, from its last bridge report. */
export function LiveBadge({ printer }: { printer: Pick<Printer, 'connection' | 'live'> }) {
  if (!printer.connection || printer.connection === 'none') return <span className="muted">Not connected</span>
  const live = printer.live
  if (!live) return <span className="badge badge-offline">Not reached yet</span>
  const seen = `Last report ${formatDateTime(live.last_seen)}`
  if (!live.online) {
    return (
      <span className="badge badge-offline" title={seen}>
        Offline
      </span>
    )
  }
  return (
    <span className={`badge badge-live-${live.state}`} title={seen}>
      {STATE_LABELS[live.state] ?? live.state}
    </span>
  )
}

/** Progress of the running job, with time left and layers. */
export function LiveProgress({ live }: { live: LiveStatus | null | undefined }) {
  if (!live || !live.online || !['preparing', 'printing', 'paused'].includes(live.state)) return null
  const pct = live.progress_pct ?? 0
  const parts = [`${pct} %`]
  const left = minutesLabel(live.remaining_min)
  if (left) parts.push(`${left} left`)
  if (live.layer !== null && live.total_layers) parts.push(`layer ${live.layer} of ${live.total_layers}`)
  const label = parts.join(', ')
  return (
    <div className="live-progress">
      {live.job_name && <div className="live-job">{live.job_name}</div>}
      <progress max={100} value={pct} aria-label={`Progress: ${label}`} />
      <div className="muted">{label}</div>
    </div>
  )
}

/** Temperatures and the printer's error, if any. */
export function LiveDetails({ live }: { live: LiveStatus | null | undefined }) {
  if (!live || !live.online) return null
  const temps = [
    live.nozzle_temp !== null ? `Nozzle ${live.nozzle_temp} °C` : null,
    live.bed_temp !== null ? `Bed ${live.bed_temp} °C` : null,
  ].filter(Boolean)
  return (
    <div className="live-details">
      {temps.length > 0 && <span className="muted">{temps.join(' · ')}</span>}
      {live.error_code && <span className="alert-text"> Printer error {live.error_code}</span>}
    </div>
  )
}
