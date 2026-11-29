import type { BatchStatus } from '../../api/types'

const STEPS: { status: BatchStatus; label: string }[] = [
  { status: 'planned', label: 'Planned' },
  { status: 'printing', label: 'Printing' },
  { status: 'printed', label: 'Printed' },
  { status: 'qc_done', label: 'QC done' },
]

const RUN_STEPS: { status: BatchStatus; label: string }[] = [
  { status: 'planned', label: 'Planned' },
  { status: 'in_progress', label: 'In progress' },
  { status: 'closed', label: 'Closed' },
]

/** Where the batch is: planned → printing → printed → QC done, or for a batch printed in runs
 * planned → in progress → closed (or cancelled). */
export function Timeline({ status, inRuns = false }: { status: BatchStatus; inRuns?: boolean }) {
  if (status === 'cancelled') {
    return (
      <p className="timeline-cancelled" role="status">
        This batch was cancelled.
      </p>
    )
  }
  const steps = inRuns ? RUN_STEPS : STEPS
  const at = steps.findIndex((s) => s.status === status)
  return (
    <ol className="timeline" aria-label="Batch progress">
      {steps.map((s, i) => (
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
