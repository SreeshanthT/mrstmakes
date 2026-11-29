import { useRef, useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Tariff, TariffSlot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { Panel } from '../../ui/Panel'
import { KSEB, slotProblem, tomorrowIst } from './tariffRules'

interface SlotRow extends TariffSlot {
  key: number
}

function AddTariff({ onSaved, onCancel }: { onSaved: () => void; onCancel: () => void }) {
  const [from, setFrom] = useState(() => tomorrowIst())
  const nextKey = useRef(KSEB.length)
  const [note, setNote] = useState('')
  const [rows, setRows] = useState<SlotRow[]>(KSEB.map((s, i) => ({ ...s, key: i })))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const problem = slotProblem(rows)
  const update = (key: number, change: Partial<TariffSlot>) => setRows(rows.map((r) => (r.key === key ? { ...r, ...change } : r)))

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (problem) return
    setBusy(true)
    setError(null)
    try {
      await api.post('/settings/tariffs/', {
        effective_from: from,
        note: note.trim(),
        slots: rows.map(({ start, end, rate_per_kwh }) => ({ start: start.trim(), end: end.trim(), rate_per_kwh: rate_per_kwh.trim() })),
      })
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Add tariff">
      <ErrorBanner message={formErrorMessage(error, ['effective_from', 'note', 'slots'])} />
      <div className="form-grid">
        <Field label="In force from" errors={fieldErrors(error, 'effective_from')} hint="Tomorrow or later: prints already costed keep their rates.">
          <input type="date" value={from} min={tomorrowIst()} onChange={(e) => setFrom(e.target.value)} required />
        </Field>
        <Field label="Note" errors={fieldErrors(error, 'note')} hint="For example KSEB ToD 2027">
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
      <fieldset className="spool-rows">
        <legend>Rates by time of day (IST)</legend>
        {rows.map((r, i) => (
          <div className="spool-row" key={r.key}>
            <label>
              From
              <input value={r.start} onChange={(e) => update(r.key, { start: e.target.value })} aria-label={`Slot ${i + 1} from`} />
            </label>
            <label>
              To
              <input value={r.end} onChange={(e) => update(r.key, { end: e.target.value })} aria-label={`Slot ${i + 1} to`} />
            </label>
            <label>
              ₹ per kWh
              <input
                inputMode="decimal"
                value={r.rate_per_kwh}
                onChange={(e) => update(r.key, { rate_per_kwh: e.target.value })}
                aria-label={`Slot ${i + 1} rate, ₹ per kWh`}
                aria-invalid={problem ? true : undefined}
                aria-describedby={problem ? 'tariff-problem' : undefined}
              />
            </label>
            {rows.length > 1 && (
              <button type="button" className="link-button" onClick={() => setRows(rows.filter((x) => x.key !== r.key))}>
                Remove<span className="visually-hidden"> slot {i + 1}</span>
              </button>
            )}
          </div>
        ))}
        <button
          type="button"
          className="link-button"
          onClick={() => setRows([...rows, { key: nextKey.current++, start: '', end: '', rate_per_kwh: '' }])}
        >
          Add slot
        </button>
        {problem && (
          <p className="field-error" id="tariff-problem" role="alert">
            {problem}
          </p>
        )}
        {fieldErrors(error, 'slots').length > 0 && <p className="field-error">{fieldErrors(error, 'slots').join(' ')}</p>}
      </fieldset>
      <div className="form-actions">
        <Button type="submit" busy={busy} disabled={!!problem}>
          Save tariff
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

/** Electricity rates by time of day (docs/05). A tariff in force is never changed: a new one is added. */
export default function TariffPanel() {
  const user = useUser()
  const { data, error, loading, reload } = useApiData((signal) => api.get<Tariff[]>('/settings/tariffs/', { signal }))
  const [adding, setAdding] = useState(false)

  return (
    <Panel title="Electricity tariff">
      <p className="muted">
        Each print is charged by the hours it ran in each slot, at the tariff in force when it started.
      </p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading label="Loading tariffs" />
      ) : (
        <ul className="plain-list">
          {(data ?? []).map((t) => (
            <li key={t.id} aria-label={`Tariff from ${t.effective_from}`}>
              <strong>From {t.effective_from}</strong> {t.note && <span className="muted">{t.note}</span>}{' '}
              {t.in_force && <span className="badge">In force</span>}
              <ul className="plain-list">
                {t.slots.map((s) => (
                  <li key={`${s.start}-${s.end}`}>
                    {s.start === s.end ? 'All day' : `${s.start}–${s.end}`}: ₹{s.rate_per_kwh} per kWh
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {can(user, PERM.changeSettings) &&
        (adding ? (
          <AddTariff
            onSaved={() => {
              setAdding(false)
              reload()
            }}
            onCancel={() => setAdding(false)}
          />
        ) : (
          <Button onClick={() => setAdding(true)}>Add tariff</Button>
        ))}
    </Panel>
  )
}
