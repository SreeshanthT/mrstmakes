import { useRef, useState } from 'react'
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
 * straight to storage, then the exact slice. A failed upload stops before anything is sliced.
 */
export default function QuoteStep({ size, model }: { size: SizeOption; model: Model }) {
  const [consent, setConsent] = useState(false)
  const [step, setStep] = useState<Step>('idle')
  const [problem, setProblem] = useState<string | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)

  async function go() {
    setProblem(null)
    try {
      setStep('checking')
      const turnstile = await turnstileToken(box.current)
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
      setStep('uploading')
      const preview = await renderPreviewPng(model, model.params.minMm)
      try {
        await upload(created.photo_upload_url, model.photo, 'image/jpeg')
        await upload(created.preview_upload_url, preview, 'image/png')
      } catch {
        // one more go with fresh links (the first ones last only minutes)
        const links = await quotes.uploadLinks(created.token)
        await upload(links.photo_upload_url, model.photo, 'image/jpeg')
        await upload(links.preview_upload_url, preview, 'image/png')
      }
      setStep('submitting')
      await quotes.submit(created.token)
      saveQuote({ token: created.token, sizeId: size.id })
      setToken(created.token)
    } catch (err) {
      setProblem(err instanceof ApiError || !(err instanceof Error) ? errorMessage(err) : err.message)
    } finally {
      setStep('idle')
    }
  }

  function startAgain() {
    saveQuote(null)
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
