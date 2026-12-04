import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { honeycomb } from '../../api/honeycomb'
import { upload } from '../../api/quotes'
import { turnstileToken } from '../../turnstile'
import { Card } from './Studio'

const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp']
const MAX_BYTES = 10 * 1024 * 1024
export const POLL_MS = 2500

/**
 * Card 1: consent, the photo, the anti-bot check, the upload straight to storage, then the cut-out on the server:
 * polls until the prepared photo is there and hands its quote token and link up. `onBusy` tells the page what is
 * happening, for the overlay on the wall.
 */
export default function PhotoUpload({ onReady, onBusy, hasPicture = false, locked = false, consent, onConsent }: {
  onReady: (token: string, preparedUrl: string) => void
  onBusy?: (text: string | null) => void
  /** a picture is on the wall already: the button offers another one */
  hasPicture?: boolean
  /** a price is being worked out or the piece is ordered: no new photo now */
  locked?: boolean
  consent: boolean
  onConsent: (given: boolean) => void
}) {
  const [busy, setBusyText] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  function setBusy(text: string | null) {
    setBusyText(text)
    onBusy?.(text)
  }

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

  const disabled = busy !== null || locked
  return (
    <Card n={1} title="Upload a photo">
      <label className="hc-check">
        <input type="checkbox" checked={consent} onChange={(e) => onConsent(e.target.checked)} />
        <span>This is my photo, or I have permission from the person in it to use it.</span>
      </label>
      <label className={`hc-btn hc-primary hc-file${disabled ? ' is-disabled' : ''}`}>
        <input type="file" accept={ACCEPTED.join(',')} onChange={(e) => void choose(e)} disabled={disabled} />
        <span>{busy ? 'Working…' : hasPicture ? 'Choose another photo' : 'Choose photo'}</span>
      </label>
      <div ref={box} />
      {busy && (
        <p role="status" className="visually-hidden">
          {busy}
        </p>
      )}
      {problem && (
        <p className="hc-err" role="alert">
          {problem}
        </p>
      )}
      <ul className="hc-tips">
        <li>Head and shoulders, face filling about half the photo</li>
        <li>Soft, even light, no harsh shadows on the face</li>
        <li>Original photo, not a screenshot (JPEG, PNG or WebP, max 10 MB)</li>
      </ul>
    </Card>
  )
}
