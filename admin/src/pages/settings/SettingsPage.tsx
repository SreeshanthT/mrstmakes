import { useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { SettingRow, Settings } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { CHOICE_LABELS, GROUPS, metaFor } from './settingsMeta'
import CalibrationNotice from './CalibrationNotice'
import TariffPanel from './TariffPanel'

const NUMBER_KINDS: SettingRow['kind'][] = ['decimal', 'integer', 'precise']

/** Same value? Stored decimals carry 2 places ("30.00") while some defaults do not ("30"). Text and choices
 * compare as text: "0919876543210" is another phone number than "919876543210". */
function sameValue(a: string, b: string, kind: SettingRow['kind']) {
  const x = a.trim()
  const y = b.trim()
  if (x === y) return true
  if (!NUMBER_KINDS.includes(kind)) return false
  return x !== '' && y !== '' && Number.isFinite(Number(x)) && Number(x) === Number(y)
}

function limits(row: SettingRow) {
  if (row.kind === 'choice') return `Default ${CHOICE_LABELS[row.default] ?? row.default}.`
  if (row.kind === 'text') return row.format ? `Use ${row.format}, or leave it empty.` : 'May be left empty.'
  return `Default ${row.default}, allowed ${row.min} to ${row.max}.`
}

function hint(row: SettingRow, extra?: string) {
  const parts = [limits(row)]
  if (row.updated_by || row.updated_at) {
    parts.push(`Changed${row.updated_by ? ` by ${row.updated_by}` : ''}${row.updated_at ? ` on ${formatDateTime(row.updated_at)}` : ''}.`)
  }
  if (extra) parts.unshift(extra)
  return parts.join(' ')
}

/** The Owner's rates and rules: every cost, price and alert reads these. */
export default function SettingsPage() {
  const user = useUser()
  const canChange = can(user, PERM.changeSettings)
  const loaded = useApiData((signal) => api.get<Settings>('/settings/', { signal }))
  // what the last save returned; shown instead of the first load
  const [saved, setSaved] = useState<Settings | null>(null)
  const settings = saved ?? loaded.data
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const keys = settings ? Object.keys(settings) : []
  const changed = keys.filter((k) => k in edits && !sameValue(edits[k], settings![k].value, settings![k].kind))

  function set(key: string, value: string) {
    setEdits((e) => ({ ...e, [key]: value }))
    setNotice(null)
  }

  function undo() {
    setEdits({})
    setError(null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!changed.length) return
    setBusy(true)
    setError(null)
    try {
      const body = Object.fromEntries(changed.map((k) => [k, edits[k].trim()]))
      const next = await api.patch<Settings>('/settings/', body)
      setSaved(next)
      setEdits({})
      setNotice(`Saved ${changed.length} ${changed.length === 1 ? 'setting' : 'settings'}.`)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  if (loaded.loading && !settings) return <Loading label="Loading settings" />
  return (
    <section>
      <PageHeader title="Settings" />
      <ErrorBanner message={loaded.error ? formErrorMessage(loaded.error) : null} onRetry={loaded.reload} />
      {settings && (
        <form onSubmit={submit} noValidate aria-label="Settings">
          <ErrorBanner message={error ? formErrorMessage(error, keys) : null} />
          {notice && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}
          {!canChange && <p className="muted">You can view these settings but not change them.</p>}
          {GROUPS.map((group) => {
            const inGroup = keys.filter((k) => metaFor(k).group === group)
            if (!inGroup.length) return null
            return (
              <fieldset key={group} className="panel" disabled={!canChange || busy}>
                <legend>{group}</legend>
                {group === 'Lithophane' && <CalibrationNotice />}
                {inGroup.map((key) => {
                  const row = settings[key]
                  const meta = metaFor(key)
                  const value = edits[key] ?? row.value
                  return (
                    <Field
                      key={key}
                      label={meta.unit ? `${meta.label} (${meta.unit})` : meta.label}
                      errors={error instanceof ApiError ? fieldErrors(error, key) : []}
                      hint={hint(row, meta.hint)}
                    >
                      {row.kind === 'choice' ? (
                        <select name={key} value={value} onChange={(e) => set(key, e.target.value)}>
                          {!(row.choices ?? []).includes(value) && (
                            <option value={value} disabled>
                              {value || 'Not set'} (not valid, pick one)
                            </option>
                          )}
                          {(row.choices ?? []).map((choice) => (
                            <option key={choice} value={choice}>
                              {CHOICE_LABELS[choice] ?? choice}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          name={key}
                          inputMode={row.kind === 'text' ? 'text' : row.kind === 'integer' ? 'numeric' : 'decimal'}
                          maxLength={row.kind === 'text' ? row.max_length : undefined}
                          value={value}
                          onChange={(e) => set(key, e.target.value)}
                        />
                      )}
                    </Field>
                  )
                })}
                {canChange &&
                  inGroup.some((k) => !sameValue(edits[k] ?? settings[k].value, settings[k].default, settings[k].kind)) && (
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => inGroup.forEach((k) => set(k, settings[k].default))}
                    >
                      Use the defaults for {group.toLowerCase()}
                    </button>
                  )}
              </fieldset>
            )
          })}
          {canChange && (
            <div className="form-actions">
              <Button type="submit" busy={busy} disabled={!changed.length}>
                {changed.length ? `Save ${changed.length} ${changed.length === 1 ? 'change' : 'changes'}` : 'Save'}
              </Button>
              {changed.length > 0 && (
                <Button variant="secondary" onClick={undo} disabled={busy}>
                  Undo changes
                </Button>
              )}
            </div>
          )}
        </form>
      )}
      <TariffPanel />
    </section>
  )
}
