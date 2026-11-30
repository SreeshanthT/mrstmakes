import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { LithophaneUnitDetail } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, canUseProduction, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { ApproveAction, PhotoForm, PreviewForm, RejectAction } from './UnitActions'

/** A photo or preview: shown inline, or as a link for HEIC, which browsers cannot show. */
function Picture({ label, url, heic }: { label: string; url: string | null; heic: boolean }) {
  if (!url) return <p className="muted">No {label.toLowerCase()} yet.</p>
  if (heic) {
    return (
      <p>
        <a href={url} target="_blank" rel="noreferrer">
          Open the {label.toLowerCase()} (HEIC)
        </a>
      </p>
    )
  }
  return <Image label={label} url={url} />
}

/** The link may point at a file that never arrived (an upload that failed): say so instead of a broken image. */
function Image({ label, url }: { label: string; url: string }) {
  const [failed, setFailed] = useState<string | null>(null)
  if (failed === url) return <p className="field-error">The {label.toLowerCase()} file is missing. Upload it again.</p>
  return <img className="unit-image" src={url} alt={label} onError={() => setFailed(url)} />
}

const isHeic = (url: string | null) => !!url && /\.heic$/i.test(url.split('?')[0])

/** One lithophane: the customer's photo, the preview they approve, then printing (docs/04). */
export default function LithophaneUnitPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const loaded = useApiData((signal) => api.get<LithophaneUnitDetail>(`/lithophane/${id}/`, { signal }), [id])
  const [current, setCurrent] = useState<LithophaneUnitDetail | null>(null)
  const [message, setMessage] = useState('')
  const u = current?.id === Number(id) ? current : loaded.data

  function done({ unit, message: text }: { unit: LithophaneUnitDetail | null; message: string }) {
    setMessage(text)
    if (unit) setCurrent(unit)
    // an upload answer's links are for the PUT; the page needs fresh download links, so it reads the unit again
    if (!unit) {
      setCurrent(null)
      loaded.reload()
    }
  }

  if (loaded.loading && !u) return <Loading label="Loading the lithophane unit" />
  if (!u) {
    return (
      <section>
        <PageHeader title="Lithophane unit">
          <Link to="/lithophane">Back to lithophane</Link>
        </PageHeader>
        <ErrorBanner message={formErrorMessage(loaded.error)} onRetry={loaded.reload} />
      </section>
    )
  }

  const canUpload = can(user, PERM.uploadLithophane) && (u.status === 'awaiting_photo' || u.status === 'preview_sent')
  const photoDeleted = !!u.photo_deleted_at
  return (
    <section>
      <PageHeader title={u.unit_code}>
        <Link to="/lithophane">Back to lithophane</Link>
      </PageHeader>
      <ErrorBanner message={loaded.error && u ? formErrorMessage(loaded.error) : null} onRetry={loaded.reload} />
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      <div className="panel">
        <dl className="facts">
          <dt>Status</dt>
          <dd>
            <StatusBadge status={u.status} />
          </dd>
          <dt>Order</dt>
          <dd>{can(user, PERM.viewOrders) ? <Link to={`/orders/${u.order}`}>{u.order_no}</Link> : u.order_no}</dd>
          <dt>Size</dt>
          <dd>{u.size || '—'}</dd>
          <dt>Consent</dt>
          <dd>{formatDateTime(u.consent_at)}</dd>
          <dt>Approved</dt>
          <dd>{formatDateTime(u.approved_at)}</dd>
          {u.batch && (
            <>
              <dt>Batch</dt>
              <dd>{canUseProduction(user) ? <Link to={`/batches/${u.batch}`}>Open the batch</Link> : 'On a plate'}</dd>
            </>
          )}
        </dl>
        {u.status === 'approved' && !u.batch && (
          <p>
            Waiting to be planned onto a plate.
            {can(user, PERM.planBatch) && canUseProduction(user) && (
              <>
                {' '}
                <Link to={`/batches/new?product=${u.product}`}>Plan a batch</Link>
              </>
            )}
          </p>
        )}
        {u.status === 'rejected' && <p>Rejected: it goes onto a new plate to be printed again.</p>}
      </div>

      <div className="unit-images">
        <section className="panel" aria-label="Customer photo">
          <h2>Photo</h2>
          {photoDeleted ? (
            <p className="muted">Deleted on {formatDateTime(u.photo_deleted_at)}, after the return window.</p>
          ) : (
            <Picture label="Photo" url={u.photo_url} heic={isHeic(u.photo_url)} />
          )}
        </section>
        <section className="panel" aria-label="Preview image">
          <h2>Preview</h2>
          <Picture label="Preview" url={u.preview_url} heic={isHeic(u.preview_url)} />
        </section>
      </div>

      {canUpload && <PhotoForm unit={u} onDone={done} />}
      {canUpload && u.has_photo && <PreviewForm unit={u} onDone={done} />}
      {can(user, PERM.approveLithophane) && u.status === 'preview_sent' && <ApproveAction unit={u} onDone={done} />}
      {can(user, PERM.rejectLithophane) && u.status === 'qc_done' && <RejectAction unit={u} onDone={done} />}
    </section>
  )
}
