import { api } from '../../api/client'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'

interface CalibrationStatus {
  lithophane: { calibrated_at: string | null; stale: boolean }
}

async function loadStatus(signal: AbortSignal): Promise<CalibrationStatus | null> {
  // a notice, not the page: if it cannot load, the settings still show without it
  return api.get<CalibrationStatus>('/settings/calibration/', { signal }).catch((err: unknown) => {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    return null
  })
}

/**
 * Shown with the lithophane estimate settings when the default print profiles changed since they were last
 * fitted: the instant estimate may then drift from the real slice (the final price is always from the slice).
 */
export default function CalibrationNotice() {
  const { data } = useApiData(loadStatus)
  const status = data?.lithophane
  if (!status?.stale) return null
  return (
    <div className="notice notice-warning" role="note">
      <p>
        The print profiles changed since the instant estimate was calibrated
        {status.calibrated_at ? ` (${formatDateTime(status.calibrated_at)})` : ''}, so estimates may drift from the
        exact price. Re-fit the estimate on the slicer worker:
      </p>
      <code>python manage.py calibrate_estimate lithophane</code>
    </div>
  )
}
