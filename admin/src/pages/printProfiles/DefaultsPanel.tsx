import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { ProfileDefaults, ProfileKind, SlicerProfile } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'

type Key = keyof ProfileDefaults

const ROWS: { key: Key; label: string; kind: ProfileKind; optional?: boolean }[] = [
  { key: 'slicer_machine_profile', label: 'Printer', kind: 'machine' },
  { key: 'lithophane_process_profile', label: 'Lithophane process', kind: 'process' },
  { key: 'lithophane_filament_profile', label: 'Lithophane filament', kind: 'filament' },
  { key: 'honeycomb_process_profile', label: 'Honeycomb process', kind: 'process', optional: true },
  { key: 'honeycomb_filament_profile', label: 'Honeycomb filament', kind: 'filament', optional: true },
  { key: 'honeycomb_white_filament_profile', label: 'Honeycomb white filament (line art)', kind: 'filament', optional: true },
]

/** The profiles each product type is sliced with, unless a size chooses its own. */
export default function DefaultsPanel({
  defaults,
  profiles,
  mayChange,
  saved,
  onChange,
  onSaved,
}: {
  defaults: ProfileDefaults
  profiles: SlicerProfile[]
  mayChange: boolean
  /** the last save worked (kept by the page: this panel starts over after each reload) */
  saved: boolean
  onChange: () => void
  onSaved: () => void
}) {
  const [values, setValues] = useState<Record<Key, string>>(
    () => Object.fromEntries(ROWS.map((r) => [r.key, defaults[r.key] === null ? '' : String(defaults[r.key])])) as Record<Key, string>,
  )
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const changed = ROWS.filter((r) => values[r.key] !== (defaults[r.key] === null ? '' : String(defaults[r.key])))

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!changed.length) return
    setBusy(true)
    setError(null)
    try {
      await api.patch('/slicer-profiles/defaults/', Object.fromEntries(changed.map((r) => [r.key, values[r.key] ? Number(values[r.key]) : null])))
      onSaved()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Defaults">
      <form onSubmit={submit} noValidate>
        <p className="muted">What each product is sliced with, unless a size chooses its own profile.</p>
        <ErrorBanner message={formErrorMessage(error, ROWS.map((r) => r.key))} />
        <div className="form-grid">
          {ROWS.map((row) => {
            const current = values[row.key]
            const options = profiles.filter((p) => p.kind === row.kind && (p.active || String(p.id) === current))
            return (
              <Field key={row.key} label={row.label} errors={fieldErrors(error, row.key)}>
                <select
                  value={current}
                  disabled={!mayChange}
                  onChange={(e) => {
                    onChange()
                    setValues((v) => ({ ...v, [row.key]: e.target.value }))
                  }}
                >
                  {(row.optional || !current) && <option value="">{row.optional ? 'None yet' : 'Choose…'}</option>}
                  {options.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                      {p.active ? '' : ' (inactive)'}
                    </option>
                  ))}
                </select>
              </Field>
            )
          })}
        </div>
        {mayChange && (
          <div className="form-actions">
            <Button type="submit" busy={busy} disabled={busy || !changed.length}>
              Save defaults
            </Button>
          </div>
        )}
        {saved && <p role="status">Defaults saved.</p>}
      </form>
    </Panel>
  )
}
