import { useEffect, useRef, useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { LithophaneSize, SizeTest } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

const POLL_MS = 3000

const hours = (minutes: number | null) => `${Math.floor((minutes ?? 0) / 60)} h ${(minutes ?? 0) % 60} min`

/** "Lithophane 0.12 mm v1 → v2" for each profile the earlier test used another version of */
function changedProfiles(test: SizeTest): string {
  const before = new Map((test.previous?.slice_profiles ?? []).map((p) => [p.kind, p]))
  return (test.slice_profiles ?? [])
    .flatMap((p) => {
      const old = before.get(p.kind)
      if (!old || (old.profile === p.profile && old.number === p.number)) return []
      return [old.profile === p.profile ? `${p.name} v${old.number} → v${p.number}` : `${old.name} → ${p.name}`]
    })
    .join(', ')
}

/** Words for a cost step key, e.g. printer_wear -> Printer wear. Profit is the percentage or the minimum profit
 * in Settings, whichever is larger (#316), so its label says so. */
const label = (key: string) =>
  key === 'profit' ? 'Profit (%, at least the minimum)' : key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ')

/**
 * Slice the bundled sample photo at this size, the way a customer's photo is sliced, to check the price
 * before the size goes on sale. Polls the size until the test is ready or failed.
 */
export default function TestSlice({ size, dirty = false }: { size: LithophaneSize; dirty?: boolean }) {
  const [test, setTest] = useState<SizeTest | null>(size.last_test ?? null)
  const [waitingFor, setWaitingFor] = useState<string | null>(
    size.last_test?.status === 'slicing' ? size.last_test.token : null,
  )
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    if (!waitingFor) return
    let stopped = false
    const poll = async () => {
      try {
        const fresh = await api.get<LithophaneSize>(`/lithophane-sizes/${size.id}/`)
        if (stopped) return
        const latest = fresh.last_test ?? null
        setTest(latest)
        if (latest && latest.status !== 'slicing') setWaitingFor(null) // also when someone else's newer test finished
        else timer.current = setTimeout(poll, POLL_MS)
      } catch (err) {
        if (!stopped) {
          setError(err)
          setWaitingFor(null)
        }
      }
    }
    timer.current = setTimeout(poll, POLL_MS)
    return () => {
      stopped = true
      if (timer.current) clearTimeout(timer.current)
    }
  }, [waitingFor, size.id])

  async function start() {
    setBusy(true)
    setError(null)
    try {
      const started = await api.post<{ token: string; status: SizeTest['status'] }>(
        `/lithophane-sizes/${size.id}/test-slice/`,
        {},
      )
      setTest((t) => ({ ...(t ?? emptyTest), token: started.token, status: started.status }))
      setWaitingFor(started.status === 'slicing' ? started.token : null)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const slicing = waitingFor !== null
  return (
    <section aria-label="Test slice" className="test-slice">
      <h3>Test slice</h3>
      <p className="muted">Slices a sample photo at this size, like a customer quote, to check the price before selling it.</p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      <Button variant="secondary" onClick={() => void start()} busy={busy || slicing} disabled={busy || slicing || dirty}>
        {slicing ? 'Slicing…' : 'Test slice'}
      </Button>
      {dirty && <p className="muted">Save your changes first: the saved size is what gets sliced.</p>}
      {slicing && <p role="status">Slicing the sample photo; this can take a few minutes.</p>}
      {!slicing && test && test.status === 'ready' && (
        <dl className="test-result">
          <dt>Price</dt>
          <dd>{formatMoney(test.final_price ?? '0')}</dd>
          <dt>Print time</dt>
          <dd>{hours(test.final_minutes)}</dd>
          <dt>Filament used</dt>
          <dd>{test.final_grams} g</dd>
          {test.slice_profiles && test.slice_profiles.length > 0 && (
            <>
              <dt>Profiles</dt>
              <dd>{test.slice_profiles.map((p) => `${p.name} v${p.number}`).join(', ')}</dd>
            </>
          )}
          {test.previous?.status === 'ready' && (
            <>
              <dt>Before</dt>
              <dd>
                {formatMoney(test.previous.final_price ?? '0')} · {hours(test.previous.final_minutes)} ·{' '}
                {test.previous.final_grams} g
                {changedProfiles(test) && <span className="muted"> ({changedProfiles(test)})</span>}
              </dd>
            </>
          )}
          {test.sliced_3mf_url && (
            <>
              <dt>Sliced file</dt>
              <dd>
                <a href={test.sliced_3mf_url}>Download .3mf</a>
              </dd>
            </>
          )}
          {test.price_steps &&
            Object.entries(test.price_steps)
              .filter(([key]) => key !== 'suggested_price')
              .map(([key, value]) => (
                <div key={key} className="test-step">
                  <dt>{label(key)}</dt>
                  <dd>{formatMoney(value)}</dd>
                </div>
              ))}
        </dl>
      )}
      {!slicing && test && test.status === 'failed' && (
        <p className="field-error">The test slice failed: {test.failure_reason || 'no reason given'}</p>
      )}
    </section>
  )
}

const emptyTest: SizeTest = {
  token: '', status: 'slicing', est_price: null, final_grams: null, final_minutes: null, final_price: null,
  sliced_3mf_url: null, failure_reason: '', created_at: '',
}
