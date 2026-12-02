import { useEffect, useState } from 'react'
import { ApiError, errorMessage } from '../../api/client'
import { quotes, type Quote } from '../../api/quotes'
import { formatPrice } from '../../format'
import CheckoutForm from '../Checkout/CheckoutForm'
import { POLL_MS, saveQuote } from './quoteSession'

const whatsapp = (): string => (import.meta.env.VITE_WHATSAPP_NUMBER as string | undefined) ?? ''

/**
 * Follows a quote while the shop slices the real model, then shows the final price. A price more than 10 %
 * above the estimate needs the customer's yes. On failure: try again, or order on WhatsApp instead.
 */
export default function QuoteStatus({ token, onStartAgain }: { token: string; onStartAgain: () => void }) {
  const [quote, setQuote] = useState<Quote | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [accepting, setAccepting] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | null = null
    const poll = async () => {
      try {
        const q = await quotes.get(token, controller.signal)
        setQuote(q)
        setProblem(null)
        if (q.status === 'slicing' || q.status === 'awaiting_upload') timer = setTimeout(poll, POLL_MS)
        else if (q.status === 'expired' || q.status === 'failed') saveQuote(null)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (err instanceof ApiError && err.status === 404) {
          saveQuote(null)
          setProblem('This quote is no longer available. Please start again.')
          return
        }
        setProblem(errorMessage(err))
        timer = setTimeout(poll, POLL_MS * 2) // a passing hiccup: keep following
      }
    }
    void poll()
    return () => {
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [token])

  async function accept() {
    setAccepting(true)
    try {
      setQuote(await quotes.accept(token))
      setProblem(null)
    } catch (err) {
      setProblem(errorMessage(err))
    } finally {
      setAccepting(false)
    }
  }

  const number = whatsapp()
  return (
    <section className="quote" aria-label="Your quote">
      {!quote && !problem && <p role="status">Checking your quote…</p>}
      {quote && (quote.status === 'slicing' || quote.status === 'awaiting_upload') && (
        <p role="status">
          Preparing your exact price: we are slicing your model for the printer. This usually takes under a minute.
        </p>
      )}
      {quote && (quote.status === 'ready' || quote.status === 'ordered') && quote.final_price && (
        <>
          <p className="estimate-price">
            <span className="estimate-label">Final price</span> {formatPrice(quote.final_price)}
          </p>
          {quote.needs_acceptance ? (
            <div className="accept">
              <p>
                Your photo needs more printing than the first estimate
                {quote.est_price && <> ({formatPrice(quote.est_price)})</>}. Please confirm the final price to continue.
              </p>
              <button type="button" className="btn btn-primary" onClick={() => void accept()} disabled={accepting}>
                Accept {formatPrice(quote.final_price)}
              </button>
            </div>
          ) : (
            <CheckoutForm quoteToken={token} price={quote.final_price}
              sizeName={quote.design ? `${quote.design.name}, ${quote.size.name}` : quote.size.name}
              design={quote.design?.name ?? null} onStartAgain={onStartAgain} />
          )}
        </>
      )}
      {quote?.status === 'failed' && (
        <div className="problem-box" role="alert">
          <p>{quote.message || 'We could not prepare this photo.'}</p>
          <button type="button" className="btn btn-secondary" onClick={onStartAgain}>
            Try again
          </button>
          {number && (
            <a className="btn btn-secondary" href={`https://wa.me/${number}?text=${encodeURIComponent(`Lithophane order, quote ${token}`)}`}>
              Order on WhatsApp instead
            </a>
          )}
        </div>
      )}
      {quote?.status === 'expired' && (
        <div className="problem-box" role="alert">
          <p>This quote has expired.</p>
          <button type="button" className="btn btn-secondary" onClick={onStartAgain}>
            Start again
          </button>
        </div>
      )}
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
    </section>
  )
}
