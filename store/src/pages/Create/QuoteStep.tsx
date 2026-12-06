import { useEffect, useRef, useState } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { quotes, upload } from '../../api/quotes'
import type { SizeOption } from '../../api/types'
import type { Model } from '../../heightmap/useHeightmap'
import { renderPreviewPng } from '../../preview/backlit'
import { turnstileToken } from '../../turnstile'
import QuoteStatus from './QuoteStatus'
import { saveQuote } from './quoteSession'

type Step = 'idle' | 'checking' | 'creating' | 'uploading' | 'submitting'

const STEP_TEXT: Record<Step, string> = {
  idle: '',
  checking: 'Checking you are not a robot…',
  creating: 'Starting your quote…',
  uploading: 'Sending your photo…',
  submitting: 'Starting the exact price…',
}

/**
 * Continue: the anti-bot check, a quote with the instant estimate, the cropped photo and the lit preview sent
 * straight to storage, then the exact slice. A failed upload stops before anything is sliced; a failed
 * submit is retried on the same quote, not a new one. This step belongs to one model: CreatePage starts a
 * new one whenever the photo or its settings change.
 */
export default function QuoteStep({ size, model }: { size: SizeOption; model: Model }) {
  const [consent, setConsent] = useState(false)
  const [step, setStep] = useState<Step>('idle')
  const [problem, setProblem] = useState<string | null>(null)
  const [token, setToken] = useState<string | null>(null)
  // a quote whose photo is uploaded but whose submit failed: Continue submits it again
  const pending = useRef<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false // a size switch or a new photo: whatever is in flight must not be saved
    }
  }, [])

  async function submit(quoteToken: string) {
    setStep('submitting')
    try {
      await quotes.submit(quoteToken)
    } catch (err) {
      // the server may have taken it already (the answer was lost): then it is slicing, follow it
      const slicing = err instanceof ApiError && err.code === 'wrong_status' &&
        (err.fields as { status?: string }).status !== 'expired'
      if (!slicing) throw err
    }
    if (!alive.current) return
    pending.current = null
    saveQuote({ token: quoteToken, sizeId: size.id })
    setToken(quoteToken)
  }

  async function go() {
    setProblem(null)
    try {
      if (pending.current) {
        await submit(pending.current)
        return
      }
      // the lit picture first: if this browser cannot draw it, the quote goes ahead with the photo alone
      let preview: Blob | null = null
      try {
        preview = await renderPreviewPng(model, model.params.minMm)
      } catch {
        preview = null
      }
      setStep('checking')
      const turnstile = await turnstileToken(box.current)
      if (!alive.current) return
      setStep('creating')
      const created = await quotes.create({
        size: size.id,
        params: { brightness: model.params.brightness, contrast: model.params.contrast },
        volume_mm3: model.stats.volume_mm3,
        detail_mm: model.stats.detail_mm,
        photo_content_type: 'image/jpeg',
        preview_content_type: 'image/png',
        consent: true,
        turnstile_token: turnstile,
      })
      if (!alive.current) return
      setStep('uploading')
      const send = async (photoUrl: string, previewUrl: string) => {
        await upload(photoUrl, model.photo, 'image/jpeg')
        if (preview) await upload(previewUrl, preview, 'image/png')
      }
      try {
        await send(created.photo_upload_url, created.preview_upload_url)
      } catch {
        // one more go with fresh links (the first ones last only minutes)
        const links = await quotes.uploadLinks(created.token)
        await send(links.photo_upload_url, links.preview_upload_url)
      }
      if (!alive.current) return
      pending.current = created.token
      await submit(created.token)
    } catch (err) {
      if (alive.current) setProblem(err instanceof ApiError || !(err instanceof Error) ? errorMessage(err) : err.message)
    } finally {
      if (alive.current) setStep('idle')
    }
  }

  function startAgain() {
    saveQuote(null)
    pending.current = null
    setToken(null)
  }

  if (token) return <QuoteStatus token={token} onStartAgain={startAgain} />

  const busy = step !== 'idle'
  return (
    <section className="quote" aria-label="Get your exact price">
      <label className="consent">
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        You may use this photo to make my lithophane. It is deleted once the order is done.
      </label>
      <div ref={box} className="turnstile" />
      <button type="button" className="btn btn-primary" disabled={!consent || busy} onClick={() => void go()}>
        Continue
      </button>
      {busy && <p role="status">{STEP_TEXT[step]}</p>}
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
    </section>
  )
}
