import { ApiError } from '../../api/client'

export const DEBOUNCE_MS = 300
export const RETRY_AFTER_THROTTLE_MS = 5000

/** What to tell the customer when the estimate fails: plain words, never an error code. */
export function estimateProblem(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Lots of changes at once. We will update the price in a moment.'
    if (error.code === 'bad_estimate') return 'We could not price this photo. Try another crop or size.'
    if (error.code === 'store_not_configured') return 'Prices are not available right now. Please try again later.'
    if (error.code === 'network_error') return error.message
  }
  return 'We could not get a price just now. Please try again.'
}
