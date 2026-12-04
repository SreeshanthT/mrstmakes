import { useEffect, useRef, useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { FrameSize, FrameSizeTest } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

const POLL_MS = 3000
/** the test is still being built or sliced; a failed price goes back to `ready` with its reason */
const WORKING: FrameSizeTest['status'][] = ['awaiting_upload', 'preparing', 'pricing']

const hours = (minutes: number | null) => `${Math.floor((minutes ?? 0) / 60)} h ${(minutes ?? 0) % 60} min`

/**
 * Build and slice the reference portrait in this frame at the default settings, the way a customer piece is
 * priced, to check the price before the size goes on sale. Polls the size until the test is priced or failed.
 */
export default function FrameTestSlice({ size, dirty = false }: { size: FrameSize; dirty?: boolean }) {
  const [test, setTest] = useState<FrameSizeTest | null>(size.last_test ?? null)
  const [waiting, setWaiting] = useState(!!size.last_test && WORKING.includes(size.last_test.status))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // the list leaves the last test out (it costs queries per row): read it from the size itself
  useEffect(() => {
    const controller = new AbortController()
    api
      .get<FrameSize>(`/honeycomb/frame-sizes/${size.id}/`, { signal: controller.signal })
      .then((fresh) => {
        const latest = fresh.last_test ?? null
        setTest(latest)
        if (latest && WORKING.includes(latest.status)) setWaiting(true)
      })
      .catch((err: unknown) => {
        if (!(err instanceof DOMException && err.name === 'AbortError')) setError(err)
      })
    return () => controller.abort()
  }, [size.id])

  useEffect(() => {
    if (!waiting) return
    let stopped = false
    const poll = async () => {
      try {
        const fresh = await api.get<FrameSize>(`/honeycomb/frame-sizes/${size.id}/`)
        if (stopped) return
        const latest = fresh.last_test ?? null
        setTest(latest)
        if (latest && !WORKING.includes(latest.status)) setWaiting(false)
        else timer.current = setTimeout(poll, POLL_MS)
      } catch (err) {
        if (!stopped) {
          setError(err)
          setWaiting(false)
        }
      }
    }
    timer.current = setTimeout(poll, POLL_MS)
    return () => {
      stopped = true
      if (timer.current) clearTimeout(timer.current)
    }
  }, [waiting, size.id])

  // the zip link lasts only minutes: ask for a fresh one when staff actually download
  async function downloadZip() {
    setError(null)
    try {
      const fresh = await api.get<FrameSize>(`/honeycomb/frame-sizes/${size.id}/`)
      const url = fresh.last_test?.zip_url
      if (url) window.location.assign(url)
      else setError(new Error('The zip of this test slice is no longer available.'))
    } catch (err) {
      setError(err)
    }
  }

  async function start() {
    setBusy(true)
    setError(null)
    try {
      await api.post(`/honeycomb/frame-sizes/${size.id}/test-slice/`, {})
      setWaiting(true)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Test slice" className="test-slice">
      <h3>Test slice</h3>
      <p className="muted">
        Builds and slices a sample portrait in this frame at the default settings, like a customer piece, to check the
        price before selling it.
      </p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      <Button variant="secondary" onClick={() => void start()} busy={busy || waiting} disabled={busy || waiting || dirty}>
        {waiting ? 'Slicing…' : 'Test slice'}
      </Button>
      {dirty && <p className="muted">Save your changes first: the saved size is what gets sliced.</p>}
      {waiting && <p role="status">Building and slicing the sample portrait; this can take a few minutes.</p>}
      {!waiting && test && test.status === 'priced' && (
        <dl className="test-result">
          <dt>Price</dt>
          <dd>{formatMoney(test.final_price ?? '0')}</dd>
          {test.est_price && (
            <>
              <dt>Estimate</dt>
              <dd>{formatMoney(test.est_price)}</dd>
            </>
          )}
          <dt>Print time</dt>
          <dd>{hours(test.final_minutes)}</dd>
          <dt>Filament used</dt>
          <dd>{test.final_grams} g</dd>
          {test.orient && (
            <>
              <dt>Orientation</dt>
              <dd>{test.orient}</dd>
            </>
          )}
          {test.slice_profiles.length > 0 && (
            <>
              <dt>Profiles</dt>
              <dd>{test.slice_profiles.map((p) => `${p.name} v${p.number}`).join(', ')}</dd>
            </>
          )}
          {test.zip_url && (
            <>
              <dt>Parts</dt>
              <dd>
                <button type="button" className="link-button" onClick={() => void downloadZip()}>
                  Download the STL zip
                </button>
              </dd>
            </>
          )}
        </dl>
      )}
      {!waiting && test && (test.status === 'failed' || (test.status === 'ready' && !!test.failure_reason)) && (
        <p className="field-error">The test slice failed: {test.failure_reason || 'no reason given'}</p>
      )}
      {!waiting && test && test.status === 'expired' && (
        <p className="muted">The last test slice has expired and its files are gone; run it again.</p>
      )}
    </section>
  )
}
