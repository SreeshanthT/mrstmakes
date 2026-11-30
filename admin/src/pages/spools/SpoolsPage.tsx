import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { Dashboard, Spool } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatGrams, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import SpoolForm from './SpoolForm'

type Editing = { mode: 'add' } | { mode: 'edit'; spool: Spool } | null

interface SpoolsData {
  spools: Spool[]
  /** Spool ids under the low-filament setting, as the dashboard reports them. */
  low: Set<number>
}

async function loadSpools(signal: AbortSignal): Promise<SpoolsData> {
  // the low-spool highlight is a bonus: if the dashboard fails, the list still shows
  const [spools, dashboard] = await Promise.all([
    api.getAll<Spool>('/spools/', { signal }),
    api.get<Dashboard>('/dashboard/', { signal }).catch((err: unknown) => {
      if (err instanceof DOMException && err.name === 'AbortError') throw err
      return null
    }),
  ])
  return { spools, low: new Set((dashboard?.low_spools ?? []).map((s) => s.spool)) }
}

function GramsLeft({ spool }: { spool: Spool }) {
  const left = Number(spool.grams_left)
  const full = Number(spool.grams_initial) || 1
  const pct = Math.max(0, Math.min(100, (left / full) * 100))
  return (
    <span className="grams">
      <span className="grams-bar" aria-hidden="true">
        <span style={{ width: `${pct}%` }} />
      </span>
      {formatGrams(spool.grams_left)} <span className="muted">of {formatGrams(spool.grams_initial)}</span>
    </span>
  )
}

export default function SpoolsPage() {
  const user = useUser()
  const { data, error, loading, reload } = useApiData(loadSpools)
  const [editing, setEditing] = useState<Editing>(null)

  const columns: Column<Spool>[] = [
    { key: 'id', header: '#', render: (s) => s.id },
    { key: 'material', header: 'Material', render: (s) => s.material },
    { key: 'colour', header: 'Colour', render: (s) => s.colour },
    { key: 'brand', header: 'Brand', render: (s) => s.brand || '—' },
    {
      key: 'left',
      header: 'Grams left',
      render: (s) => (
        <>
          <GramsLeft spool={s} />
          {data?.low.has(s.id) && <span className="badge badge-low">Low</span>}
          {Number(s.grams_left) <= 0 && <span className="badge">Empty</span>}
        </>
      ),
    },
  ]
  const showCost = can(user, PERM.viewCosts)
  if (showCost) {
    columns.push({ key: 'cost', header: 'Cost per kg', align: 'right', render: (s) => formatMoney(s.cost_per_kg) })
  }
  if (can(user, PERM.changeSpool)) columns.push({
    key: 'edit',
    header: '',
    render: (s) => (
      <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', spool: s })}>
        Edit<span className="visually-hidden"> spool {s.id}</span>
      </button>
    ),
  })

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Spools">
        {!editing && can(user, PERM.addSpool) && <Button onClick={() => setEditing({ mode: 'add' })}>Add spool</Button>}
      </PageHeader>
      {editing && (
        <SpoolForm
          key={editing.mode === 'edit' ? editing.spool.id : 'new'}
          showCost={showCost}
          spool={editing.mode === 'edit' ? editing.spool : undefined}
          onSaved={saved}
          onCancel={() => setEditing(null)}
        />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading label="Loading spools" />
      ) : (
        <Table
          caption="Spools"
          columns={columns}
          rows={data?.spools ?? []}
          rowKey={(s) => s.id}
          empty="No spools yet."
          rowClassName={(s) => (data?.low.has(s.id) ? 'row-low' : undefined)}
        />
      )}
    </section>
  )
}
