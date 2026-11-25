import type { BatchStatus } from '../../api/types'

const STEPS: { status: BatchStatus; label: string }[] = [
  { status: 'planned', label: 'Planned' },
  { status: 'printing', label: 'Printing' },
  { status: 'printed', label: 'Printed' },
  { status: 'qc_done', label: 'QC done' },
]

/** Where the batch is: planned → printing → printed → QC done (or cancelled). */
export function Timeline({ status }: { status: BatchStatus }) {
  if (status === 'cancelled') {
    return (
      <p className="timeline-cancelled" role="status">
        This batch was cancelled.
      </p>
    )
  }
  const at = STEPS.findIndex((s) => s.status === status)
  return (
    <ol className="timeline" aria-label="Batch progress">
      {STEPS.map((s, i) => (
        <li
          key={s.status}
          className={i < at ? 'done' : i === at ? 'current' : undefined}
          aria-current={i === at ? 'step' : undefined}
        >
          {s.label}
        </li>
      ))}
    </ol>
  )
}
