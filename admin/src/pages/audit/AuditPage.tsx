import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { AuditEntry } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'

const ACTIONS = ['create', 'update', 'delete', 'login', 'adjust_stock']
/** The filters, each kept in the URL so a link can open one row's history. */
const FILTERS = ['table', 'row', 'action', 'actor', 'from', 'to'] as const
type Filters = Record<(typeof FILTERS)[number], string>

/** A value as one line; objects and lists as JSON. */
function show(value: unknown): string {
  if (value === undefined) return '—'
  if (value === null) return 'empty'
  if (value === '') return '(blank)'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

const LONG = 80

function Value({ value }: { value: unknown }) {
  const text = show(value)
  if (text.length <= LONG) return <code>{text}</code>
  return (
    <details className="audit-long">
      <summary><code>{text.slice(0, LONG)}…</code> <span className="link-button audit-more">Show all</span></summary>
      <pre>{typeof value === 'object' ? JSON.stringify(value, null, 2) : text}</pre>
    </details>
  )
}

/** What changed: one line per key, before → after (a create has only after, a delete only before). */
function Changes({ entry }: { entry: AuditEntry }) {
  const keys = [...new Set([...Object.keys(entry.before ?? {}), ...Object.keys(entry.after ?? {})])]
  if (keys.length === 0) return <span className="muted">No details</span>
  return (
    <ul className="plain-list audit-changes">
      {keys.map((k) => (
        <li key={k}>
          <strong>{k}</strong>:{' '}
          {k in (entry.before ?? {}) && <><Value value={entry.before[k]} /> → </>}
          <Value value={k in (entry.after ?? {}) ? entry.after[k] : undefined} />
        </li>
      ))}
    </ul>
  )
}

const NONE = Object.fromEntries(FILTERS.map((f) => [f, ''])) as Filters

/** The filter form, started from the URL's filters (remounted whenever they change, so it never shows stale ones). */
function FilterForm({ applied, tables, onApply }: { applied: Filters; tables: string[]; onApply: (f: Filters) => void }) {
  const [typed, setTyped] = useState<Filters>(applied)
  function submit(event: FormEvent) {
    event.preventDefault()
    onApply(typed)
  }
  const set = (f: keyof Filters) => (e: { target: { value: string } }) => setTyped({ ...typed, [f]: e.target.value })
  return (
      <form className="filters" role="search" aria-label="Filter the audit log" onSubmit={submit}>
        <label>
          Table
          <select value={typed.table} onChange={set('table')}>
            <option value="">Any</option>
            {tables.map((t) => <option key={t} value={t}>{t}</option>)}
            {typed.table && !tables.includes(typed.table) && <option value={typed.table}>{typed.table}</option>}
          </select>
        </label>
        <label>
          Row id
          <input value={typed.row} onChange={set('row')} />
        </label>
        <label>
          Action
          <select value={typed.action} onChange={set('action')}>
            <option value="">Any</option>
            {ACTIONS.map((a) => <option key={a} value={a}>{a.replace('_', ' ')}</option>)}
          </select>
        </label>
        <label>
          User
          <input value={typed.actor} placeholder="username" onChange={set('actor')} />
        </label>
        <label>
          From
          <input type="date" value={typed.from} onChange={set('from')} />
        </label>
        <label>
          To
          <input type="date" value={typed.to} onChange={set('to')} />
        </label>
        <Button type="submit" variant="secondary">Filter</Button>
        <Button variant="secondary" onClick={() => onApply(NONE)}>Clear</Button>
      </form>
  )
}

/** Admin → Audit log: who changed what and when, newest first (#353). Owner only. */
export default function AuditPage() {
  const [params, setParams] = useSearchParams()
  const applied = Object.fromEntries(FILTERS.map((f) => [f, (params.get(f) ?? '').trim()])) as Filters
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1
  const tables = useApiData((signal) => api.get<string[]>('/audit/tables/', { signal }))
  const key = FILTERS.map((f) => applied[f]).join('|')
  const log = useApiData(
    (signal) => api.get<Page<AuditEntry>>('/audit/', { query: { ...applied, page: page > 1 ? page : undefined }, signal }),
    [key, page],
  )

  function go(filters: Filters, to: number) {
    const next = new URLSearchParams()
    for (const f of FILTERS) if (filters[f].trim()) next.set(f, filters[f].trim())
    if (to > 1) next.set('page', String(to))
    setParams(next)
  }
  const data = log.data

  return (
    <section>
      <PageHeader title="Audit log" eyebrow="Admin" />
      <FilterForm key={key} applied={applied} tables={tables.data ?? []} onApply={(f) => go(f, 1)} />
      <ErrorBanner message={log.error ? formErrorMessage(log.error, []) : null} onRetry={log.reload} />
      {log.loading && !data ? (
        <Loading label="Loading the audit log" />
      ) : log.error ? null : (
        <>
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Audit log</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Who</th>
                  <th scope="col">Action</th>
                  <th scope="col">Row</th>
                  <th scope="col">Changes</th>
                </tr>
              </thead>
              <tbody>
                {(data?.results ?? []).length === 0 ? (
                  <tr><td colSpan={5} className="table-empty">No entries match.</td></tr>
                ) : (data?.results ?? []).map((e) => (
                  <tr key={e.id}>
                    <td>{formatDateTime(e.occurred_at)}</td>
                    <td>{e.actor ?? <span className="muted">system</span>}</td>
                    <td>{e.action.replace('_', ' ')}</td>
                    <td>{e.table} <span className="muted">#{e.row}</span></td>
                    <td><Changes entry={e} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button variant="secondary" disabled={!data.previous || log.loading} onClick={() => go(applied, page - 1)}>Previous</Button>
              <span className="muted">Page {page} · {data.count} entries</span>
              <Button variant="secondary" disabled={!data.next || log.loading} onClick={() => go(applied, page + 1)}>Next</Button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
