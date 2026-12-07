import { useRef, useState } from 'react'
import { ApiError, api, formErrorMessage } from '../../api/client'
import { newIdempotencyKey } from '../../api/idempotency'
import type { Shipment } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

const SIDES = [
  { key: 'length', label: 'Length (cm)' },
  { key: 'width', label: 'Width (cm)' },
  { key: 'height', label: 'Height (cm)' },
] as const

/** A weight in whole grams, 1 to 30 000 (the API's ShipSerializer). */
const goodWeight = (v: string) => /^\d+$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= 30000
/** A side in cm with at most one decimal, 0.1 to 200. */
const goodSide = (v: string) => /^\d+(\.\d)?$/.test(v.trim()) && Number(v) >= 0.1 && Number(v) <= 200

/**
 * Ship a `ready` order (#351): the packed parcel's weight and size go to the carrier, which books the label; the
 * stocked lines leave stock. One Idempotency-Key per parcel, kept across retries, so a retry after a lost answer
 * gets the same shipment back instead of booking a second label.
 */
export function ShipCard({ orderId, onShipped, onStale }: {
  orderId: number
  onShipped: (shipment: Shipment) => void
  /** the order moved meanwhile (someone else shipped or cancelled it) */
  onStale: () => void
}) {
  const [weight, setWeight] = useState('')
  const [sides, setSides] = useState({ length: '', width: '', height: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const key = useRef<string | null>(null)
  const valid = goodWeight(weight) && SIDES.every((s) => goodSide(sides[s.key]))

  async function ship() {
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setError(null)
    try {
      const shipment = await api.post<Shipment>(`/orders/${orderId}/ship/`, {
        weight_g: Number(weight.trim()),
        dimensions_cm: SIDES.map((s) => sides[s.key].trim()),
      }, { headers: { 'Idempotency-Key': key.current } })
      key.current = null
      onShipped(shipment)
    } catch (err) {
      setError(err)
      // the key is kept: the API stores only a success, so a retry after an error is a fresh attempt
      if (err instanceof ApiError && err.code === 'wrong_status') onStale()
    } finally {
      setBusy(false)
    }
  }

  const carrierDown = error instanceof ApiError && error.code === 'carrier_unavailable'
  return (
    <section className="panel" aria-label="Ship">
      <h2>Ship</h2>
      <p className="muted">Weigh and measure the packed parcel. Shipping books the label and takes the stocked lines out of stock.</p>
      <ErrorBanner message={carrierDown
        ? 'The courier did not answer, so the order is not shipped yet. Try again in a moment.'
        : error ? formErrorMessage(error, ['weight_g', 'dimensions_cm']) : null} />
      <div className="action-row">
        <label>
          Weight (g)
          <input inputMode="numeric" value={weight} onChange={(e) => setWeight(e.target.value)} aria-invalid={!!weight && !goodWeight(weight)} />
        </label>
        {SIDES.map((s) => (
          <label key={s.key}>
            {s.label}
            <input inputMode="decimal" value={sides[s.key]} aria-invalid={!!sides[s.key] && !goodSide(sides[s.key])}
              onChange={(e) => setSides({ ...sides, [s.key]: e.target.value })} />
          </label>
        ))}
        <Button busy={busy} disabled={!valid} onClick={() => void ship()}>
          {carrierDown ? 'Try again' : 'Ship order'}
        </Button>
      </div>
      <p className="muted">Weight 1 to 30 000 g; each side 0.1 to 200 cm.</p>
    </section>
  )
}
