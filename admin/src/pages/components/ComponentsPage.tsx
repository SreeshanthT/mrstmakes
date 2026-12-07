import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { Component } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import ComponentForm from './ComponentForm'
import { UNITS } from './units'

type Editing = { mode: 'add' } | { mode: 'edit'; component: Component } | null

const load = (signal: AbortSignal) => api.getAll<Component>('/components/', { signal })

/** Bought parts and their cost per unit (#317): what a finished piece needs besides its prints. */
export default function ComponentsPage() {
  const user = useUser()
  const { data, error, loading, reload } = useApiData(load)
  const [editing, setEditing] = useState<Editing>(null)
  const canEdit = can(user, PERM.changeComponent)

  const columns: Column<Component>[] = [
    {
      key: 'name',
      header: 'Component',
      render: (c) => (
        <>
          {c.name}
          {!c.active && <span className="badge">Inactive</span>}
        </>
      ),
    },
    { key: 'unit', header: 'Unit', render: (c) => UNITS[c.unit] },
  ]
  if (can(user, PERM.viewCosts)) {
    columns.push({ key: 'cost', header: 'Cost', align: 'right', render: (c) => formatMoney(c.unit_cost) })
  }
  columns.push({ key: 'notes', header: 'Notes', render: (c) => c.notes || '—' })
  if (canEdit) columns.push({
    key: 'edit',
    header: '',
    render: (c) => (
      <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', component: c })}>
        Edit<span className="visually-hidden"> {c.name}</span>
      </button>
    ),
  })

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Components">
        {!editing && can(user, PERM.addComponent) && (
          <Button onClick={() => setEditing({ mode: 'add' })}>Add component</Button>
        )}
      </PageHeader>
      <p className="muted">
        Bought parts that go into a finished piece, such as the LED strip, USB port and switch of a lithophane
        frame. The bills of materials of lithophane sizes and honeycomb frames pick from this list.
      </p>
      {editing && (
        <ComponentForm
          key={editing.mode === 'edit' ? editing.component.id : 'new'}
          component={editing.mode === 'edit' ? editing.component : undefined}
          showCost={can(user, PERM.viewCosts)}
          onSaved={saved}
          onCancel={() => setEditing(null)}
        />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading label="Loading components" />
      ) : (
        <Table caption="Components" columns={columns} rows={data ?? []} rowKey={(c) => c.id}
          empty="No components yet." />
      )}
    </section>
  )
}
