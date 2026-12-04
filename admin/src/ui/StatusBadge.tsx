import { toneOf } from './statusTone'

/** A status word as a pill with a dot, coloured by its family (ok, warning, problem, under way, other). */
export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`badge badge-${status.replace(/[^a-z0-9_-]/gi, '')} tone-${toneOf(status)}`}>
      {status.replace(/_/g, ' ')}
    </span>
  )
}
