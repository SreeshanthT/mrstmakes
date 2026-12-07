import { useState } from 'react'
import { formErrorMessage } from '../../api/client'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

/**
 * A count and a reason for a stock change: an adjust (signed, never 0) or a scrap (a positive count). The parent
 * sends it and throws on a refusal, which is shown here.
 */
export function CountForm({
  label,
  submit,
  signed,
  hint,
  onSubmit,
  onCancel,
}: {
  /** the group's accessible name, e.g. "Adjust lot 4" */
  label: string
  submit: string
  /** an adjust takes + or -; a scrap a positive count */
  signed: boolean
  hint?: string
  onSubmit: (qty: number, reason: string) => Promise<void>
  onCancel: () => void
}) {
  const [qty, setQty] = useState(signed ? '' : '1')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const valid = (signed ? /^[-+]?[1-9]\d*$/ : /^[1-9]\d*$/).test(qty.trim()) && reason.trim() !== ''

  async function send() {
    setBusy(true)
    setError(null)
    try {
      await onSubmit(Number(qty.trim()), reason.trim())
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="subform" role="group" aria-label={label}>
      <ErrorBanner message={error ? formErrorMessage(error, []) : null} />
      <div className="action-row">
        <label>
          {signed ? 'Change (+ or −)' : 'How many'}
          <input inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
        </label>
        <label>
          Why
          <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </label>
        <Button variant={signed ? 'primary' : 'danger'} busy={busy} disabled={!valid} onClick={() => void send()}>
          {submit}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
      {hint && <p className="muted">{hint}</p>}
    </div>
  )
}
