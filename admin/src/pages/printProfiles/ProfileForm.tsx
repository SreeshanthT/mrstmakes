import { useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { ProfileFields, ProfileKind, SlicerProfile, SlicerValue, SlicerVersion } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'
import { advancedText, fieldHint, parseAdvanced, shown } from './profileValues'

const KIND_LABELS: Record<ProfileKind, string> = { machine: 'Machine', process: 'Process', filament: 'Filament' }

interface Current {
  settings: Record<string, SlicerValue>
  versions: SlicerVersion[]
}

/**
 * Add or edit a print profile (Owner and Production Manager). The common settings have their own inputs; any
 * other setting of the base preset goes in Advanced. Empty means "as the base preset". Saving sends the full
 * set of overrides, so the API saves the next version, or none when nothing changed; older versions stay as
 * they were, with the quotes and print files made from them.
 */
export default function ProfileForm({
  profile,
  fields,
  mayChange,
  onSaved,
  onCancel,
}: {
  profile?: SlicerProfile
  fields: ProfileFields
  mayChange: boolean
  onSaved: () => void
  onCancel: () => void
}) {
  const overrides = profile?.current?.overrides ?? {}
  const [kind, setKind] = useState<ProfileKind>(profile?.kind ?? 'process')
  const [name, setName] = useState(profile?.name ?? '')
  const [basePreset, setBasePreset] = useState(profile?.base_preset ?? '')
  const [active, setActive] = useState(profile?.active ?? true)
  const [note, setNote] = useState('')
  const curated = fields.curated[kind] ?? {}
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.keys(curated).map((key) => [key, shown(overrides[key])])),
  )
  const [advanced, setAdvanced] = useState(() => advancedText(overrides, curated))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  // an existing profile: its merged settings (shown as "now …") and its versions
  const { data: current } = useApiData(async (signal): Promise<Current | null> => {
    if (!profile) return null
    const [settings, versions] = await Promise.all([
      api.get<{ settings: Record<string, SlicerValue> }>(`/slicer-profiles/${profile.id}/settings/`, { signal }),
      api.get<SlicerVersion[]>(`/slicer-profiles/${profile.id}/versions/`, { signal }),
    ])
    return { settings: settings.settings, versions }
  }, [profile?.id])

  const presets = fields.base_presets.filter((p) => p.kind === kind)
  // the API names each bad setting under fields.overrides.<key>
  const overrideMap = (): Record<string, unknown> => {
    const all = error instanceof ApiError ? error.fields.overrides : undefined
    if (all && typeof all === 'object' && !Array.isArray(all)) return all as Record<string, unknown>
    return all ? { _advanced: all } : {}
  }
  const messages = (value: unknown): string[] =>
    value === undefined || value === null ? [] : Array.isArray(value) ? value.flatMap(messages) : [String(value)]
  const overrideErrors = (key: string): string[] => messages(overrideMap()[key])
  const advancedErrors = (): string[] =>
    Object.entries(overrideMap())
      .filter(([key]) => !(key in curated))
      .flatMap(([, value]) => messages(value))

  function changeKind(next: ProfileKind) {
    setKind(next)
    setBasePreset('')
    setValues(Object.fromEntries(Object.keys(fields.curated[next] ?? {}).map((key) => [key, ''])))
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    const { values: extra, bad } = parseAdvanced(advanced)
    // a common setting has its own input: typed in Advanced too, one of the two would be silently lost
    const twice = Object.keys(extra).filter((key) => key in curated)
    if (bad.length || twice.length) {
      const problems = [
        ...(bad.length ? [`Write each as key = value: ${bad.join(', ')}`] : []),
        ...twice.map((key) => `Use the ${curated[key].label} field for ${key}.`),
      ]
      setError(new ApiError(400, 'validation_error', '', { overrides: { _advanced: problems } }))
      return
    }
    const chosen: Record<string, SlicerValue> = { ...extra }
    for (const [key, value] of Object.entries(values)) if (value.trim() !== '') chosen[key] = value.trim()
    setBusy(true)
    setError(null)
    try {
      if (profile) {
        const body: Record<string, unknown> = { overrides: chosen, note: note.trim() }
        if (name.trim() !== profile.name) body.name = name.trim()
        if (active !== profile.active) body.active = active
        await api.patch(`/slicer-profiles/${profile.id}/`, body)
      } else {
        await api.post('/slicer-profiles/', {
          name: name.trim(), kind, base_preset: basePreset, overrides: chosen, note: note.trim(),
        })
      }
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  const readOnly = !mayChange
  return (
    <Panel title={profile ? `Edit profile ${profile.name}` : 'Add profile'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['name', 'kind', 'base_preset', 'overrides', 'note', 'active'])} />
        <div className="form-grid">
          <Field label="Name" errors={fieldErrors(error, 'name')}>
            <input value={name} onChange={(e) => setName(e.target.value)} required readOnly={readOnly} />
          </Field>
          {profile ? (
            <Field label="Kind" hint={`Based on ${profile.base_preset}`}>
              <input value={KIND_LABELS[profile.kind]} readOnly />
            </Field>
          ) : (
            <>
              <Field label="Kind" errors={fieldErrors(error, 'kind')}>
                <select value={kind} onChange={(e) => changeKind(e.target.value as ProfileKind)}>
                  {(['process', 'filament', 'machine'] as const).map((k) => (
                    <option key={k} value={k}>
                      {KIND_LABELS[k]}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Base preset" errors={fieldErrors(error, 'base_preset')} hint="What every other setting comes from">
                <select value={basePreset} onChange={(e) => setBasePreset(e.target.value)} required>
                  <option value="">Choose…</option>
                  {presets.map((p) => (
                    <option key={p.file} value={p.file}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </Field>
            </>
          )}
          {Object.entries(curated).map(([key, field]) => {
            const set = (value: string) => setValues((v) => ({ ...v, [key]: value }))
            const now = current?.settings[key] !== undefined ? shown(current.settings[key]) : undefined
            return (
              <Field key={key} label={field.label} errors={overrideErrors(key)} hint={fieldHint(field, now)}>
                {field.type === 'choice' || field.type === 'bool' ? (
                  <select value={values[key] ?? ''} onChange={(e) => set(e.target.value)} disabled={readOnly}>
                    <option value="">As the base preset</option>
                    {(field.type === 'bool' ? ['1', '0'] : field.choices ?? []).map((c) => (
                      <option key={c} value={c}>
                        {field.type === 'bool' ? (c === '1' ? 'On' : 'Off') : c}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    inputMode={field.type === 'int' ? 'numeric' : 'decimal'}
                    value={values[key] ?? ''}
                    placeholder="As the base preset"
                    onChange={(e) => set(e.target.value)}
                    readOnly={readOnly}
                  />
                )}
              </Field>
            )
          })}
        </div>
        <Field
          label="Advanced"
          errors={advancedErrors()}
          hint="Any other setting of the base preset, one per line: key = value (a list as [&quot;70&quot;])"
        >
          <textarea rows={5} value={advanced} onChange={(e) => setAdvanced(e.target.value)} readOnly={readOnly} />
        </Field>
        {profile && (
          <Field label="Active" errors={fieldErrors(error, 'active')} hint="An inactive profile cannot be chosen">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} disabled={readOnly} />
          </Field>
        )}
        {!readOnly && (
          <Field label="Note" errors={fieldErrors(error, 'note')} hint="Why it changed; kept with the version">
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />
          </Field>
        )}
        <div className="form-actions">
          {!readOnly && (
            <Button type="submit" busy={busy}>
              {profile ? 'Save profile' : 'Add profile'}
            </Button>
          )}
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
        </div>
      </form>
      {current && current.versions.length > 0 && (
        <section aria-label="Versions">
          <h3>Versions</h3>
          <p className="muted">Each save is a new version; quotes and print files keep the one they were sliced with.</p>
          <ol className="version-list" reversed>
            {current.versions.map((v) => (
              <li key={v.id}>
                v{v.number} · {formatDateTime(v.created_at)}
                {v.created_by ? ` · ${v.created_by}` : ''}
                {v.note ? ` · ${v.note}` : ''}
                <span className="muted"> · {Object.keys(v.overrides).length} changed setting(s)</span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </Panel>
  )
}
