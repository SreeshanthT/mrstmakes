import { useRef, useState } from 'react'
import { api } from '../../../api/client'
import type { Spool } from '../../../api/types'
import { formatGrams } from '../../../format'
import { useApiData } from '../../../hooks/useApiData'

interface SlotRow {
  key: number
  slot: string
  spool: string
}

/**
 * Which spool feeds each filament number of the sliced job (filament 1 for a single colour). Used by
 * Start and by assigning a printer. Returns the rows' problem, the body to send and the fieldset.
 */
export function useSpoolSlots(legend: string, help: string) {
  const spools = useApiData(async (signal) => {
    const all = await api.getAll<Spool>('/spools/', { signal })
    return all.filter((s) => Number(s.grams_left) > 0)
  })
  const [rows, setRows] = useState<SlotRow[]>([{ key: 0, slot: '1', spool: '' }])
  const nextKey = useRef(1)
  const update = (key: number, change: Partial<SlotRow>) => setRows(rows.map((r) => (r.key === key ? { ...r, ...change } : r)))
  const used = rows.filter((r) => r.spool)
  const slots = used.map((r) => r.slot.trim())
  const problem = slots.some((s) => !/^[1-9][0-9]{0,2}$/.test(s))
    ? 'A filament number is 1, 2, 3 and so on.'
    : new Set(slots).size !== slots.length
      ? 'Each filament number can be used once.'
      : null
  const body = used.map((r) => ({ slot: r.slot.trim(), spool: Number(r.spool) }))

  const fieldset = (
    <fieldset className="spool-rows">
      <legend>{legend}</legend>
      <p className="muted">{help}</p>
      {rows.map((r, i) => (
        <div className="spool-row" key={r.key}>
          <label>
            Filament number
            <input
              inputMode="numeric"
              value={r.slot}
              onChange={(e) => update(r.key, { slot: e.target.value })}
              aria-label={`Filament number, row ${i + 1}`}
            />
          </label>
          <label>
            Spool for filament {r.slot || i + 1}
            <select value={r.spool} onChange={(e) => update(r.key, { spool: e.target.value })}>
              <option value="">No spool</option>
              {(spools.data ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  #{s.id} {s.material} {s.colour} ({formatGrams(s.grams_left)} left)
                </option>
              ))}
            </select>
          </label>
        </div>
      ))}
      {rows.length < 16 && (
        <button
          type="button"
          className="link-button"
          onClick={() => setRows([...rows, { key: nextKey.current++, slot: String(rows.length + 1), spool: '' }])}
        >
          Add filament
        </button>
      )}
      {problem && <p className="field-error">{problem}</p>}
    </fieldset>
  )
  const reset = () => setRows([{ key: nextKey.current++, slot: '1', spool: '' }])
  return { problem, body, fieldset, reset }
}
