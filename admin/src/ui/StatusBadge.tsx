/** A status word as a badge, e.g. printer free/busy or batch planned/in_progress/closed. */
export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge badge-${status.replace(/[^a-z0-9_-]/gi, '')}`}>{status.replace(/_/g, ' ')}</span>
}
