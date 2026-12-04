import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { honeycomb } from '../../api/honeycomb'
import { upload } from '../../api/quotes'
import { turnstileToken } from '../../turnstile'

const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp']
const MAX_BYTES = 10 * 1024 * 1024
export const POLL_MS = 2500

/**
 * Consent, the photo, the anti-bot check, the upload straight to storage, then the cut-out on the server: polls
 * until the prepared photo is there and hands its quote token and link up.
 */
export default function PhotoUpload({ onReady }: { onReady: (token: string, preparedUrl: string) => void }) {
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  async function waitUntilPrepared(token: string): Promise<string> {
    for (;;) {
      await new Promise((r) => setTimeout(r, POLL_MS))
      if (!alive.current) throw new Error('stopped')
      const quote = await honeycomb.get(token)
      if (quote.status === 'ready' && quote.prepared_url) return quote.prepared_url
      if (quote.status !== 'preparing') {
        throw new ApiError(409, quote.status, quote.message || 'This photo could not be prepared. Please try another one.')
      }
    }
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setProblem(null)
    if (!consent) {
      setProblem('Please tick the box to confirm you may use this photo.')
      return
    }
    if (!ACCEPTED.includes(file.type)) {
      setProblem(
        /hei[cf]/i.test(file.type) || /\.hei[cf]$/i.test(file.name)
          ? 'iPhone HEIC photos cannot be used here. Please choose a JPEG or PNG.'
          : 'Please choose a photo: JPEG, PNG or WebP.',
      )
      return
    }
    if (file.size > MAX_BYTES) {
      setProblem('This photo is larger than 10 MB. Please choose a smaller one.')
      return
    }
    try {
      setBusy('Checking you are not a robot…')
      const turnstile = await turnstileToken(box.current)
      setBusy('Sending your photo…')
      const created = await honeycomb.create({ photo_content_type: file.type, consent: true, turnstile_token: turnstile })
      await upload(created.photo_upload_url, file, file.type)
      await honeycomb.submit(created.token)
      setBusy('Cutting you out of the background…')
      const prepared = await waitUntilPrepared(created.token)
      if (alive.current) onReady(created.token, prepared)
    } catch (err) {
      if (!alive.current) return
      setProblem(err instanceof Error && err.message === 'stopped' ? null : errorMessage(err))
    } finally {
      if (alive.current) setBusy(null)
    }
  }

  return (
    <section className="photo-step" aria-label="Your photo">
      <label className="consent">
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} /> I have the right
        to use this photo, and agree to it being used to make my order.
      </label>
      <label className="file-pick">
        <span className="btn btn-primary">Choose a portrait</span>
        <input type="file" accept={ACCEPTED.join(',')} onChange={(e) => void choose(e)} className="visually-hidden"
          disabled={busy !== null || !consent} />
      </label>
      <div ref={box} />
      {busy && (
        <p role="status" className="muted">
          {busy}
        </p>
      )}
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      <p className="muted">A clear, well-lit photo of faces works best. We cut the person out of the background.</p>
    </section>
  )
}
