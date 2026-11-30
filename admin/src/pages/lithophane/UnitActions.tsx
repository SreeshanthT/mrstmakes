import { useState, type ReactNode } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { LithophaneUnitDetail } from '../../api/types'
import { toLocalInput } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { IMAGE_TYPES, imageType } from './unitStatus'

interface Done {
  unit: LithophaneUnitDetail | null
  message: string
}

/**
 * POST the action (photo or preview), then PUT the file to the upload link it answers with.
 * If the PUT fails the unit already points at a file that is not there, so the page reloads it and says so.
 */
function ImageForm({
  unit,
  title,
  action,
  extra,
  blocked = false,
  fields = [],
  note,
  onDone,
  children,
}: {
  unit: LithophaneUnitDetail
  title: string
  action: 'photo' | 'preview'
  extra?: () => Record<string, string>
  /** a reason the form cannot be sent yet (e.g. a field left empty) */
  blocked?: boolean
  fields?: string[]
  note?: ReactNode
  onDone: (d: Done) => void
  children?: (error: unknown) => ReactNode
}) {
  const [file, setFile] = useState<File | null>(null)
  const [picker, setPicker] = useState(0) // a new key clears the file input after an upload
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const type = file ? imageType(file) : null

  async function upload() {
    if (!file || !type || blocked) return
    setBusy(true)
    setError(null)
    let answer: LithophaneUnitDetail
    try {
      answer = await api.post<LithophaneUnitDetail>(`/lithophane/${unit.id}/${action}/`, { ...extra?.(), content_type: type })
    } catch (err) {
      setError(err)
      setBusy(false)
      // the unit moved on meanwhile: reload it, and keep the reason on the page (this form may go away)
      if (err instanceof ApiError && err.code === 'wrong_status') onDone({ unit: null, message: err.message })
      return
    }
    try {
      await api.putFile(answer.upload_url ?? '', file, type)
    } catch (err) {
      setBusy(false)
      const why = (err instanceof ApiError ? err.message : 'The upload failed').replace(/\.\s*$/, '')
      setError(new ApiError(0, 'upload_failed', `${why}. The file did not upload: choose it and upload again.`))
      onDone({ unit: null, message: '' })
      return
    }
    setBusy(false)
    setFile(null)
    setPicker((n) => n + 1)
    onDone({ unit: null, message: `${title} uploaded.` })
  }

  return (
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      {note}
      <ErrorBanner message={formErrorMessage(error, ['content_type', ...fields])} />
      <div className="form-grid">
        {children?.(error)}
        <Field
          label={`${title} file`}
          errors={[
            ...fieldErrors(error, 'content_type'),
            ...(file && !type ? ['Choose a JPEG, PNG, WebP or HEIC image.'] : []),
          ]}
        >
          <input key={picker} type="file" accept={IMAGE_TYPES.join(',')} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
      </div>
      <div className="form-actions">
        <Button onClick={() => void upload()} busy={busy} disabled={!file || !type || blocked}>
          Upload {title.toLowerCase()}
        </Button>
      </div>
    </section>
  )
}

export function PhotoForm({ unit, onDone }: { unit: LithophaneUnitDetail; onDone: (d: Done) => void }) {
  const [consent, setConsent] = useState(() => toLocalInput(new Date()))
  const [size, setSize] = useState(unit.size)
  const consentValid = !!consent && !Number.isNaN(new Date(consent).getTime())
  return (
    <ImageForm
      unit={unit}
      title="Photo"
      action="photo"
      fields={['consent_at', 'size']}
      blocked={!consentValid}
      extra={() => ({ consent_at: new Date(consent).toISOString(), size: size.trim() })}
      onDone={onDone}
      note={
        unit.has_preview ? (
          <p className="muted">A new photo throws the preview away: the unit goes back to awaiting photo.</p>
        ) : (
          <p className="muted">The customer's photo from WhatsApp, after they agreed to its use.</p>
        )
      }
    >
      {(error) => (
        <>
          <Field
            label="Consent given at"
            errors={[...fieldErrors(error, 'consent_at'), ...(consentValid ? [] : ['Enter when the customer agreed.'])]} hint="When the customer agreed to the photo being used.">
            <input type="datetime-local" value={consent} max={toLocalInput(new Date())} onChange={(e) => setConsent(e.target.value)} />
          </Field>
          <Field label="Size" errors={fieldErrors(error, 'size')}>
            <input value={size} maxLength={20} placeholder="e.g. A5" onChange={(e) => setSize(e.target.value)} />
          </Field>
        </>
      )}
    </ImageForm>
  )
}

export function PreviewForm({ unit, onDone }: { unit: LithophaneUnitDetail; onDone: (d: Done) => void }) {
  return (
    <ImageForm
      unit={unit}
      title="Preview"
      action="preview"
      onDone={onDone}
      note={<p className="muted">The preview sent to the customer on WhatsApp for their OK.</p>}
    />
  )
}

/** The customer said OK to the preview: printing is unlocked (docs/06 POST /lithophane/{id}/approve/). */
export function ApproveAction({ unit, onDone }: { unit: LithophaneUnitDetail; onDone: (d: Done) => void }) {
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function approve() {
    setBusy(true)
    setError(null)
    try {
      const next = await api.post<LithophaneUnitDetail>(`/lithophane/${unit.id}/approve/`)
      onDone({ unit: next, message: 'Approved. The unit can now be planned onto a plate.' })
    } catch (err) {
      setError(err)
      setBusy(false)
      // the unit moved on meanwhile: reload it, and keep the reason on the page (this form may go away)
      if (err instanceof ApiError && err.code === 'wrong_status') onDone({ unit: null, message: err.message })
    }
  }

  return (
    <section className="panel" aria-label="Approval">
      <h2>Customer approval</h2>
      <ErrorBanner message={formErrorMessage(error)} />
      {confirming ? (
        <div className="confirm" role="group" aria-label="Confirm approval">
          <p>Did the customer say OK to this preview? Approving lets the unit be printed.</p>
          <div className="form-actions">
            <Button onClick={() => void approve()} busy={busy}>
              Yes, the customer approved
            </Button>
            <Button variant="secondary" onClick={() => setConfirming(false)} disabled={busy}>
              Not yet
            </Button>
          </div>
        </div>
      ) : (
        <Button onClick={() => setConfirming(true)}>Customer approved</Button>
      )}
    </section>
  )
}

/** A unit that passed QC is found faulty: it goes back to be printed again. */
export function RejectAction({ unit, onDone }: { unit: LithophaneUnitDetail; onDone: (d: Done) => void }) {
  const [reason, setReason] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function reject() {
    setBusy(true)
    setError(null)
    try {
      const next = await api.post<LithophaneUnitDetail>(`/lithophane/${unit.id}/reject/`, { reason: reason.trim() })
      setReason('')
      onDone({ unit: next, message: 'Rejected. The unit goes onto a new plate to be printed again.' })
    } catch (err) {
      setError(err)
      // the unit moved on meanwhile: reload it, and keep the reason on the page (this form may go away)
      if (err instanceof ApiError && err.code === 'wrong_status') onDone({ unit: null, message: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-label="Reject after QC">
      <h2>Reject after QC</h2>
      <p className="muted">For a unit found faulty after it passed QC. It is printed again.</p>
      <ErrorBanner message={formErrorMessage(error, ['reason'])} />
      <Field label="What is wrong" errors={fieldErrors(error, 'reason')}>
        <input value={reason} maxLength={200} placeholder="e.g. crack across the face" onChange={(e) => setReason(e.target.value)} />
      </Field>
      <div className="form-actions">
        <Button variant="danger" onClick={() => void reject()} busy={busy} disabled={!reason.trim()}>
          Reject unit
        </Button>
      </div>
    </section>
  )
}
