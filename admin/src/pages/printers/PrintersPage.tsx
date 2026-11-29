import { useState } from 'react'
import { Link } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { Batch, Printer } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney, wearRatePerHour } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { usePolling } from '../../hooks/usePolling'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import PrinterForm from './PrinterForm'
import { LiveBadge, LiveDetails, LiveProgress } from './live'

type Editing = { mode: 'add' } | { mode: 'edit'; printer: Printer } | null

export default function PrintersPage() {
  const user = useUser()
  const showCost = can(user, PERM.viewCosts)
  // the printer form holds the cost figures, so adding and editing also need the cost permission
  const canAdd = showCost && can(user, PERM.addPrinter)
  const canEdit = showCost && can(user, PERM.changePrinter)
  const { data, error, loading, reload } = useApiData((signal) => api.getAll<Printer>('/printers/', { signal }))
  const [editing, setEditing] = useState<Editing>(null)
  // live status from the shop bridge; paused while a form is open so typing is never disturbed
  usePolling(reload, { busy: loading, enabled: editing === null })
  const [unassigning, setUnassigning] = useState(false)
  const canRun = can(user, PERM.runBatch)
  // the batches a printer can be given: printed in runs, planned or in progress
  const open = useApiData(
    async (signal) => {
      if (!canRun) return [] as Batch[]
      const pages = await Promise.all(
        ['planned', 'in_progress'].map((status) => api.get<Page<Batch>>('/batches/', { query: { status }, signal })),
      )
      return pages.flatMap((p) => p.results).filter((b) => b.printer === null)
    },
    [canRun],
  )

  async function assign(p: Printer, batchId: string) {
    if (!batchId) return
    setUnassigning(true)
    setActionError(null)
    try {
      await api.post(`/batches/${batchId}/assign-printer/`, { printer: p.id })
      reload()
    } catch (err) {
      setActionError(err)
    } finally {
      setUnassigning(false)
    }
  }
  const [actionError, setActionError] = useState<unknown>(null)

  async function unassign(p: Printer) {
    setUnassigning(true)
    setActionError(null)
    try {
      await api.post(`/printers/${p.id}/unassign/`)
      reload()
    } catch (err) {
      setActionError(err)
    } finally {
      setUnassigning(false)
    }
  }

  const columns: Column<Printer>[] = [
    { key: 'code', header: 'Code', render: (p) => <strong>{p.code}</strong> },
    { key: 'name', header: 'Name', render: (p) => p.name },
    { key: 'model', header: 'Model', render: (p) => p.model || '—' },
    { key: 'status', header: 'Status', render: (p) => <StatusBadge status={p.status} /> },
    {
      key: 'live',
      header: 'Live',
      render: (p) => (
        <>
          <LiveBadge printer={p} />
          <LiveProgress live={p.live} />
          <LiveDetails live={p.live} />
        </>
      ),
    },
    {
      key: 'batch',
      header: 'Prints for',
      render: (p) =>
        p.assignment ? (
          <>
            <Link to={`/batches/${p.assignment.batch}`}>{p.assignment.batch_no}</Link>{' '}
            {can(user, PERM.runBatch) && (
              <button type="button" className="link-button" disabled={unassigning} onClick={() => void unassign(p)}>
                Unassign<span className="visually-hidden"> {p.code}</span>
              </button>
            )}
          </>
        ) : (
          <span className="muted">No batch</span>
        ),
    },
  ]
  if (canRun && (open.data ?? []).length > 0) columns.push({
    key: 'assign',
    header: 'Assign to',
    render: (p) =>
      p.active && p.status !== 'maintenance' ? (
        <select
          aria-label={`Assign ${p.code} to a batch`}
          value=""
          disabled={unassigning}
          onChange={(e) => void assign(p, e.target.value)}
        >
          <option value="">{p.assignment ? 'Move to…' : 'Choose a batch…'}</option>
          {(open.data ?? [])
            .filter((b) => b.id !== p.assignment?.batch)
            .map((b) => (
              <option key={b.id} value={b.id}>
                {b.batch_no}
              </option>
            ))}
        </select>
      ) : null,
  })
  columns.push(
    { key: 'watts', header: 'Avg watts', align: 'right', render: (p) => p.avg_watts },
    { key: 'active', header: 'Active', render: (p) => (p.active ? 'Yes' : 'No') },
  )
  if (showCost) {
    columns.push(
      { key: 'cost', header: 'Purchase cost', align: 'right', render: (p) => formatMoney(p.purchase_cost) },
      { key: 'life', header: 'Life (h)', align: 'right', render: (p) => p.life_hours ?? '—' },
      {
        key: 'wear',
        header: 'Wear / hour',
        align: 'right',
        render: (p) => {
          const rate = wearRatePerHour(p)
          return rate === null ? '—' : formatMoney(rate)
        },
      },
    )
  }
  if (canEdit) {
    columns.push(
      {
        key: 'edit',
        header: '',
        render: (p) => (
          <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', printer: p })}>
            Edit<span className="visually-hidden"> {p.code}</span>
          </button>
        ),
      },
    )
  }

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Printers">
        {canAdd && !editing && <Button onClick={() => setEditing({ mode: 'add' })}>Add printer</Button>}
      </PageHeader>
      {editing && (
        <PrinterForm
          key={editing.mode === 'edit' ? editing.printer.id : 'new'}
          printer={editing.mode === 'edit' ? editing.printer : undefined}
          onSaved={saved}
          onCancel={() => setEditing(null)}
          canConnect={can(user, PERM.changePrinter)}
        />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      <ErrorBanner message={actionError ? formErrorMessage(actionError) : null} />
      {loading && !data ? (
        <Loading label="Loading printers" />
      ) : (
        <Table caption="Printers" columns={columns} rows={data ?? []} rowKey={(p) => p.id} empty="No printers yet." />
      )}
      {!canAdd && !canEdit && <p className="muted">Printers are added and edited by the Owner.</p>}
    </section>
  )
}
