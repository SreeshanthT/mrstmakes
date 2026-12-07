import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError, api, formErrorMessage } from '../../api/client'
import { newIdempotencyKey } from '../../api/idempotency'
import type { ShipmentDetail, ShipmentItem } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'

/** Refusals that mean the page is out of date: someone else returned or restocked it, or a lost answer was a success. */
const STALE = ['wrong_status', 'restock_exceeds_shipped', 'idempotency_key_reused']

/**
 * Post an action with an Idempotency-Key. The API keeps only a success under the key: after an answered error the
 * next try takes a new key, after a lost answer (status 0) the same one, so a retry gets the first success back.
 * A refusal that means the page is stale reloads it.
 */
function useAction<T>(onStale: () => void) {
  const key = useRef<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  async function run(path: string, body: unknown, done: (answer: T) => void) {
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setError(null)
    try {
      const answer = await api.post<T>(path, body, { headers: { 'Idempotency-Key': key.current } })
      key.current = null
      done(answer)
    } catch (err) {
      setError(err)
      if (err instanceof ApiError && err.status !== 0) key.current = null
      if (err instanceof ApiError && STALE.includes(err.code)) onStale()
    } finally {
      setBusy(false)
    }
  }
  return { run, busy, error }
}

/** The parcel came back: a refused delivery (RTO) or a customer return. The order becomes returned. */
function MarkReturned({ shipment, onDone, onStale }: {
  shipment: ShipmentDetail
  onDone: (s: ShipmentDetail) => void
  onStale: () => void
}) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const action = useAction<ShipmentDetail>(onStale)
  if (!open) return <Button variant="secondary" onClick={() => setOpen(true)}>Mark returned</Button>
  return (
    <div className="subform" role="group" aria-label="Mark returned">
      <ErrorBanner message={action.error ? formErrorMessage(action.error, []) : null} />
      <p>
        {shipment.status === 'delivered'
          ? 'The customer sent it back after delivery.'
          : 'The parcel is coming back undelivered (RTO).'} The order becomes returned; restock what is fine after
        you inspect it.
      </p>
      <div className="action-row">
        <label>
          Reason (optional)
          <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </label>
        <Button busy={action.busy} onClick={() => void action.run(`/shipments/${shipment.id}/return/`, { reason: reason.trim() }, onDone)}>
          Mark returned
        </Button>
        <Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </div>
  )
}

/** After inspection, the good units go back to the lots they shipped from; damaged ones are left out. */
function Restock({ shipment, onDone, onStale }: {
  shipment: ShipmentDetail
  onDone: (s: ShipmentDetail) => void
  onStale: () => void
}) {
  const lines = shipment.items.filter((i) => i.from_stock && i.restockable > 0)
  const [counts, setCounts] = useState<Record<number, string>>({})
  const [reason, setReason] = useState('inspected OK')
  const action = useAction<ShipmentDetail>(onStale)
  if (lines.length === 0) return <p className="muted">Nothing left to restock from this shipment.</p>

  const asked = lines
    .map((i) => ({ item: i, qty: (counts[i.order_item] ?? '').trim() }))
    .filter((l) => l.qty !== '' && !(/^\d+$/.test(l.qty) && Number(l.qty) === 0))
  const notNumber = asked.some((l) => !/^\d+$/.test(l.qty))
  const tooMany = asked.some((l) => /^\d+$/.test(l.qty) && Number(l.qty) > l.item.restockable)
  const valid = asked.length > 0 && !notNumber && !tooMany && reason.trim() !== ''

  return (
    <div className="subform" role="group" aria-label="Restock">
      <ErrorBanner message={action.error ? formErrorMessage(action.error, []) : null} />
      <ul className="plain-list">
        {lines.map((i) => (
          <li key={i.order_item}>
            <label>
              {i.name} <span className="muted">{i.sku}</span>: back to stock (up to {i.restockable})
              <input inputMode="numeric" value={counts[i.order_item] ?? ''}
                aria-invalid={!!counts[i.order_item] && (!/^\d+$/.test(counts[i.order_item].trim()) || Number(counts[i.order_item]) > i.restockable)}
                onChange={(e) => setCounts({ ...counts, [i.order_item]: e.target.value })} />
            </label>
          </li>
        ))}
      </ul>
      <div className="action-row">
        <label>
          What the inspection found
          <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </label>
        <Button busy={action.busy} disabled={!valid} onClick={() => void action.run(`/shipments/${shipment.id}/restock/`, {
          items: asked.map((l) => ({ order_item: l.item.order_item, qty: Number(l.qty), reason: reason.trim() })),
        }, (s) => {
          setCounts({})
          onDone(s)
        })}>
          Restock
        </Button>
      </div>
      {notNumber && <p className="problem" role="alert">Counts are whole numbers.</p>}
      {tooMany && <p className="problem" role="alert">A count is more than can go back.</p>}
    </div>
  )
}

/** One parcel: its label, tracking, lines, and the return and restock steps (#351). */
export default function ShipmentPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const loaded = useApiData((signal) => api.get<ShipmentDetail>(`/shipments/${id}/`, { signal }), [id])
  const [current, setCurrent] = useState<ShipmentDetail | null>(null)
  const s = current?.id === Number(id) ? current : loaded.data
  const stale = () => {
    setCurrent(null)
    loaded.reload()
  }

  if (loaded.loading && !s) return <Loading label="Loading the shipment" />
  if (!s) return <ErrorBanner message={formErrorMessage(loaded.error)} onRetry={loaded.reload} />

  const returnable = (s.order_status === 'shipped' || s.order_status === 'delivered') && s.status !== 'lost'
  const itemColumns: Column<ShipmentItem>[] = [
    { key: 'name', header: 'Product', render: (i) => <>{i.name} <span className="muted">{i.sku}</span></> },
    { key: 'kind', header: 'Packing', render: (i) => (i.from_stock ? 'From stock' : 'Made to order') },
    { key: 'qty', header: 'Qty', align: 'right', render: (i) => i.qty },
    { key: 'shipped', header: 'Shipped from stock', align: 'right', render: (i) => (i.from_stock ? i.shipped : '—') },
    { key: 'back', header: 'Can go back', align: 'right', render: (i) => (i.from_stock ? i.restockable : '—') },
  ]

  return (
    <section>
      <p>
        <Link to="/shipments">← Shipments</Link>
      </p>
      <PageHeader title={`${s.carrier || 'Shipment'} ${s.awb}`} eyebrow="Shipment">
        {s.label_url && <a className="btn btn-secondary" href={s.label_url} target="_blank" rel="noreferrer">Download label</a>}
      </PageHeader>
      <dl className="facts">
        <div><dt>Status</dt><dd><StatusBadge status={s.status} /></dd></div>
        <div><dt>Order</dt><dd><Link to={`/orders/${s.order}`}>{s.order_no}</Link> · <StatusBadge status={s.order_status} /></dd></div>
        <div><dt>Shipped</dt><dd>{formatDateTime(s.shipped_at)}</dd></div>
        <div><dt>Delivered</dt><dd>{formatDateTime(s.delivered_at)}</dd></div>
      </dl>

      {returnable && can(user, PERM.markReturn) && (
        <Panel title="Return">
          <MarkReturned shipment={s} onDone={setCurrent} onStale={stale} />
        </Panel>
      )}
      {s.order_status === 'returned' && can(user, PERM.restock) && (
        <Panel title="Restock">
          <Restock key={s.items.reduce((n, i) => n + i.restockable, 0)} shipment={s} onDone={setCurrent} onStale={stale} />
        </Panel>
      )}

      <Panel title="Items">
        <Table caption="Items" columns={itemColumns} rows={s.items} rowKey={(i) => i.order_item} />
      </Panel>
      <Panel title="Tracking">
        {s.events.length === 0 ? (
          <p className="muted">No tracking updates yet.</p>
        ) : (
          <ol className="plain-list">
            {s.events.map((e) => (
              <li key={e.id}>
                {formatDateTime(e.occurred_at)} · {e.status.replace(/_/g, ' ')}{e.location && <span className="muted"> · {e.location}</span>}
              </li>
            ))}
          </ol>
        )}
      </Panel>
    </section>
  )
}
