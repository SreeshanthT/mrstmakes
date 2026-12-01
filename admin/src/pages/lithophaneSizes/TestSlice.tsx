import { useEffect, useRef, useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { LithophaneSize, SizeTest } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

const POLL_MS = 3000

/** Words for a cost step key, e.g. printer_wear -> Printer wear */
const label = (key: string) => key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ')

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
          <dd>
            {Math.floor((test.final_minutes ?? 0) / 60)} h {(test.final_minutes ?? 0) % 60} min
          </dd>
          <dt>Filament used</dt>
          <dd>{test.final_grams} g</dd>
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
