import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { SlicerImport } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'

const POLL_MS = 2000
const MAX_BYTES = 1024 * 1024

function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(reader.error ?? new Error('The file could not be read.'))
    reader.readAsText(file)
  })
}

/**
 * Import a user preset exported from Bambu Studio (a process or filament .json). The slicer worker resolves the
 * system presets it is based on, keeps what differs from our base preset, and makes a profile; settings it
 * could not take are listed with the reason.
 */
export default function ImportPreset({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'process' | 'filament'>('process')
  const [preset, setPreset] = useState<Record<string, unknown> | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<SlicerImport | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    if (!job || job.status !== 'pending') return
    let stopped = false
    const poll = async () => {
      try {
        const fresh = await api.get<SlicerImport>(`/slicer-profile-imports/${job.id}/`)
        if (stopped) return
        setError(null)
        if (fresh.status === 'pending') timer.current = setTimeout(poll, POLL_MS)
        else {
          setJob(fresh)
          if (fresh.status === 'done') onDone()
        }
      } catch (err) {
        // a failed check is not a failed import: say so and keep checking (the worker may still finish)
        if (!stopped) {
          setError(err)
          timer.current = setTimeout(poll, POLL_MS * 2)
        }
      }
    }
    timer.current = setTimeout(poll, POLL_MS)
    return () => {
      stopped = true
      if (timer.current) clearTimeout(timer.current)
    }
  }, [job, onDone])

  async function pick(file: File | undefined) {
    setPreset(null)
    setFileError(null)
    if (!file) return
    if (file.size > MAX_BYTES) {
      setFileError('The file is larger than 1 MB.')
      return
    }
    try {
      const parsed: unknown = JSON.parse(await readText(file))
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('not an object')
      const data = parsed as Record<string, unknown>
      setPreset(data)
      if (!name && typeof data.name === 'string') setName(data.name)
      if ('filament_settings_id' in data || 'filament_type' in data) setKind('filament')
      else if ('print_settings_id' in data || 'layer_height' in data) setKind('process')
    } catch {
      setFileError('This is not a Bambu Studio preset file (.json).')
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!preset) {
      setFileError('Choose the preset file exported from Bambu Studio.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      setJob(await api.post<SlicerImport>('/slicer-profiles/import/', { name: name.trim(), kind, preset }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const waiting = job?.status === 'pending'
  return (
    <Panel title="Import from Bambu Studio">
      <form onSubmit={submit} noValidate>
        <p className="muted">
          In Bambu Studio, export the process or filament preset as a .json file, then choose it here.
        </p>
        <ErrorBanner message={formErrorMessage(error, ['name', 'kind', 'preset'])} />
        <div className="form-grid">
          <Field label="Preset file" errors={fileError ? [fileError] : fieldErrors(error, 'preset')}>
            <input type="file" accept=".json,application/json" onChange={(e) => void pick(e.target.files?.[0])} />
          </Field>
          <Field label="Profile name" errors={fieldErrors(error, 'name')}>
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </Field>
          <Field label="Kind" errors={fieldErrors(error, 'kind')}>
            <select value={kind} onChange={(e) => setKind(e.target.value as 'process' | 'filament')}>
              <option value="process">Process</option>
              <option value="filament">Filament</option>
            </select>
          </Field>
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy || waiting} disabled={busy || waiting || job?.status === 'done'}>
            Import
          </Button>
          <Button variant="secondary" onClick={onCancel}>
            {job?.status === 'done' ? 'Close' : 'Cancel'}
          </Button>
        </div>
      </form>
      {waiting && <p role="status">Importing on the slicer worker…</p>}
      {job?.status === 'failed' && (
        <p className="field-error" role="alert">
          The import failed: {job.failure_reason}
        </p>
      )}
      {job?.status === 'done' && (
        <div role="status">
          <p>Imported as {job.name}.</p>
          {job.dropped_keys.length > 0 && (
            <>
              <p className="muted">These settings were left out:</p>
              <ul>
                {job.dropped_keys.map((d) => (
                  <li key={d.key}>
                    <code>{d.key}</code>: {d.reason}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </Panel>
  )
}
