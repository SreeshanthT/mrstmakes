import { useEffect, useState, type FormEvent } from 'react'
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

interface RowProblems {
  spool?: string
  grams?: string
}

/** Checks made before sending, by row key. */
function checkRows(rows: Row[]): Record<number, RowProblems> {
  const problems: Record<number, RowProblems> = {}
  const seen = new Set<string>()
  for (const r of rows) {
    const p: RowProblems = {}
    if (!r.spool) p.spool = 'Choose a spool.'
    else if (seen.has(r.spool)) p.spool = 'This spool is listed twice.'
    if (!(Number(r.grams) > 0)) p.grams = 'Enter the grams used (more than 0).'
    if (r.spool) seen.add(r.spool)
    if (p.spool || p.grams) problems[r.key] = p
  }
  return problems
}

/** API messages for one row: DRF nested errors by position, or a service error naming the spool. */
function apiRowErrors(error: unknown, index: number, spoolId: string): { spool: string[]; grams: string[] } {
  const none = { spool: [], grams: [] }
  if (!(error instanceof ApiError)) return none
  if (error.code === 'validation_error') {
    const rows = error.fields.spools
    const row = Array.isArray(rows) ? (rows[index] as Record<string, unknown> | undefined) : undefined
    if (!row || typeof row !== 'object') return none
    const wrap = new ApiError(400, 'validation_error', '', row)
    return { spool: fieldErrors(wrap, 'spool_id'), grams: fieldErrors(wrap, 'grams_used') }
  }
  return String(error.fields.spool_id) === spoolId ? { spool: [error.message], grams: [] } : none
}

/** A clock for the default end time, so "now" stays now while the form is open. */
function useMinuteClock(): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  return now
}

/** The printer's figures, when it ended the job but a person must confirm (docs/04). */
function fromPrinter(batch: Batch): { endedAt: string | null; rows: Row[] } {
  const report = batch.printer_report
  if (!report || !('ended_at' in report)) return { endedAt: null, rows: [{ key: 0, spool: '', grams: '' }] }
  const mapping = batch.slot_spools ?? {}
  const spoolIds = Object.values(mapping)
  const grams = Object.entries(report.grams ?? {})
  const single = spoolIds.length === 1 && grams.length === 1
  // grams per spool, added up when two filament numbers share a spool (as the API does)
  const perSpool = new Map<string, number>()
  const unmatched: string[] = []
  for (const [slot, g] of grams) {
    const spool = mapping[slot] ?? (single ? spoolIds[0] : undefined)
    if (spool === undefined) unmatched.push(g)
    else perSpool.set(String(spool), (perSpool.get(String(spool)) ?? 0) + Number(g))
  }
  const rows: Row[] = [
    ...[...perSpool].map(([spool, g], i) => ({ key: i, spool, grams: g.toFixed(2) })),
    ...unmatched.map((g, i) => ({ key: perSpool.size + i, spool: '', grams: g })),
  ]
  // the input holds minutes only: round the end up, so it is never before a start inside that minute
  const end = new Date(report.ended_at)
  if (end.getSeconds() || end.getMilliseconds()) end.setSeconds(60, 0)
  const capped = end.getTime() > Date.now() ? new Date() : end
  return {
    endedAt: toLocalInput(capped),
    rows: rows.length ? rows : [{ key: 0, spool: spoolIds.length === 1 ? String(spoolIds[0]) : '', grams: '' }],
  }
}

export function FinishForm({ batch, onDone }: { batch: Batch; onDone: (b: Batch) => void }) {
  const [prefill] = useState(() => fromPrinter(batch))
  const spools = useApiData(async (signal) => {
    const all = await api.getAll<Spool>('/spools/', { signal })
    return all.filter((s) => Number(s.grams_left) > 0)
  })
  const now = useMinuteClock()
  // null = "when Finish is pressed"; set once the user picks a time
  const [endedAt, setEndedAt] = useState<string | null>(prefill.endedAt)
  const [rows, setRows] = useState<Row[]>(prefill.rows)
  const [nextKey, setNextKey] = useState(prefill.rows.length)
  const [problems, setProblems] = useState<Record<number, RowProblems>>({})
  const [timeProblem, setTimeProblem] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  function changeRows(next: Row[]) {
    setRows(next)
    setProblems({})
    setError(null) // row positions and spools changed: old messages no longer fit
  }
  const update = (key: number, change: Partial<Row>) => changeRows(rows.map((r) => (r.key === key ? { ...r, ...change } : r)))
  const remove = (key: number) => changeRows(rows.filter((r) => r.key !== key))
  function add() {
    changeRows([...rows, { key: nextKey, spool: '', grams: '' }])
    setNextKey((k) => k + 1)
  }

  const spoolErrorOnRow =
    error instanceof ApiError && error.code !== 'validation_error' && rows.some((r) => String(error.fields.spool_id) === r.spool)
  const banner = spoolErrorOnRow ? null : formErrorMessage(error, ['ended_at', 'spools'])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const found = checkRows(rows)
    setProblems(found)
    const ended = endedAt === null ? new Date() : new Date(endedAt)
    let badTime: string | null = null
    if (Number.isNaN(ended.getTime())) badTime = 'Enter the end time.'
    else if (batch.started_at && ended < new Date(batch.started_at)) badTime = 'The end time is before the start time.'
    else if (ended.getTime() > Date.now() + 60_000) badTime = 'The end time is in the future.'
    setTimeProblem(badTime)
    if (Object.keys(found).length || badTime || rows.length === 0) return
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
          <ErrorBanner message={spools.error ? formErrorMessage(spools.error) : banner} onRetry={spools.error ? spools.reload : undefined} />
          <div className="form-grid">
            <Field
              label="Ended at"
              errors={[...(timeProblem ? [timeProblem] : []), ...fieldErrors(error, 'ended_at')]}
              hint={
                endedAt === null
                  ? 'Now, when you press Finish. Change it if printing ended earlier.'
                  : prefill.endedAt && endedAt === prefill.endedAt
                    ? 'When the printer reported the end (your local time)'
                    : 'Your local time'
              }
            >
              <input
                type="datetime-local"
                value={endedAt ?? toLocalInput(now)}
                onChange={(e) => setEndedAt(e.target.value)}
                required
              />
            </Field>
          </div>
          <fieldset className="spool-rows">
            <legend>Filament used</legend>
            {rows.map((r, i) => {
              const fromApi = apiRowErrors(error, i, r.spool)
              const mine = problems[r.key] ?? {}
              return (
                <div className="spool-row" key={r.key}>
                  <Field label={`Spool ${i + 1}`} errors={[...(mine.spool ? [mine.spool] : []), ...fromApi.spool]}>
                    <select value={r.spool} onChange={(e) => update(r.key, { spool: e.target.value })}>
                      <option value="">Choose a spool</option>
                      {(spools.data ?? []).map((s) => (
                        <option key={s.id} value={s.id}>
                          #{s.id} {s.material} {s.colour} ({formatGrams(s.grams_left)} left)
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label={`Grams used, spool ${i + 1}`} errors={[...(mine.grams ? [mine.grams] : []), ...fromApi.grams]}>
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
