import { useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../../api/client'
import type { Batch, Spool } from '../../../api/types'
import { formatGrams, toLocalInput } from '../../../format'
import { useApiData } from '../../../hooks/useApiData'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { Field } from '../../../ui/Field'
import { Loading } from '../../../ui/Loading'
import { Panel } from '../../../ui/Panel'

interface Row {
  key: number
  spool: string
  grams: string
}

/** Problems found before sending, by row index ("" = the whole list). */
function checkRows(rows: Row[]): Record<number, string> {
  const problems: Record<number, string> = {}
  const seen = new Set<string>()
  rows.forEach((r, i) => {
    if (!r.spool) problems[i] = 'Choose a spool.'
    else if (seen.has(r.spool)) problems[i] = 'This spool is listed twice.'
    else if (!(Number(r.grams) > 0)) problems[i] = 'Enter the grams used (more than 0).'
    seen.add(r.spool)
  })
  return problems
}

/** Messages the API gave for one row: validation errors by index, or a service error naming the spool. */
function rowErrorsFromApi(error: unknown, index: number, spoolId: string): string[] {
  if (!(error instanceof ApiError)) return []
  if (error.code === 'validation_error') {
    const rows = error.fields.spools
    return Array.isArray(rows) ? fieldErrors(new ApiError(400, 'x', '', { row: rows[index] }), 'row') : []
  }
  return String(error.fields.spool_id) === spoolId ? [error.message] : []
}

export function FinishForm({ batch, onDone }: { batch: Batch; onDone: (b: Batch) => void }) {
  const spools = useApiData(async (signal) => {
    const all = await api.getAll<Spool>('/spools/', { signal })
    return all.filter((s) => Number(s.grams_left) > 0)
  })
  const [endedAt, setEndedAt] = useState(() => toLocalInput(new Date()))
  const [rows, setRows] = useState<Row[]>([{ key: 0, spool: '', grams: '' }])
  const [nextKey, setNextKey] = useState(1)
  const [problems, setProblems] = useState<Record<number, string>>({})
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const update = (key: number, change: Partial<Row>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...change } : r)))
  const remove = (key: number) => setRows((rs) => rs.filter((r) => r.key !== key))
  function add() {
    setRows((rs) => [...rs, { key: nextKey, spool: '', grams: '' }])
    setNextKey((k) => k + 1)
  }

  const spoolErrorShownOnRow =
    error instanceof ApiError && error.code !== 'validation_error' && rows.some((r) => String(error.fields.spool_id) === r.spool)
  const banner = spoolErrorShownOnRow ? null : formErrorMessage(error, ['ended_at', 'spools'])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const found = checkRows(rows)
    setProblems(found)
    if (Object.keys(found).length) return
    const ended = new Date(endedAt)
    if (Number.isNaN(ended.getTime())) {
      setError(new ApiError(400, 'validation_error', 'Enter the end time', { ended_at: ['Enter the end time.'] }))
      return
    }
    setBusy(true)
    setError(null)
    try {
      onDone(
        await api.post<Batch>(`/batches/${batch.id}/finish/`, {
          ended_at: ended.toISOString(),
          spools: rows.map((r) => ({ spool_id: Number(r.spool), grams_used: r.grams })),
        }),
      )
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="Finish printing">
      {spools.loading && !spools.data ? (
        <Loading label="Loading spools" />
      ) : (
        <form onSubmit={submit} noValidate>
          <ErrorBanner message={spools.error ? formErrorMessage(spools.error) : banner} />
          <div className="form-grid">
            <Field label="Ended at" errors={fieldErrors(error, 'ended_at')} hint="Your local time">
              <input type="datetime-local" value={endedAt} onChange={(e) => setEndedAt(e.target.value)} required />
            </Field>
          </div>
          <fieldset className="spool-rows">
            <legend>Filament used</legend>
            {rows.map((r, i) => {
              const messages = [...(problems[i] ? [problems[i]] : []), ...rowErrorsFromApi(error, i, r.spool)]
              return (
                <div className="spool-row" key={r.key}>
                  <Field label={`Spool ${i + 1}`} errors={messages}>
                    <select value={r.spool} onChange={(e) => update(r.key, { spool: e.target.value })}>
                      <option value="">Choose a spool</option>
                      {(spools.data ?? []).map((s) => (
                        <option key={s.id} value={s.id}>
                          #{s.id} {s.material} {s.colour} ({formatGrams(s.grams_left)} left)
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label={`Grams used, spool ${i + 1}`}>
                    <input inputMode="decimal" value={r.grams} onChange={(e) => update(r.key, { grams: e.target.value })} />
                  </Field>
                  {rows.length > 1 && (
                    <button type="button" className="link-button" onClick={() => remove(r.key)}>
                      Remove<span className="visually-hidden"> spool {i + 1}</span>
                    </button>
                  )}
                </div>
              )
            })}
            <button type="button" className="link-button" onClick={add}>
              Add another spool
            </button>
          </fieldset>
          <div className="form-actions">
            <Button type="submit" busy={busy}>
              Finish printing
            </Button>
          </div>
        </form>
      )}
    </Panel>
  )
}
