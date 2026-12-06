import { describe, expect, it, vi } from 'vitest'
import { apiError, mockApi } from '../test/api'
import { ApiError, api, errorMessage, fieldErrors } from './client'

describe('store API client', () => {
  it('turns the shared error shape into an ApiError with fields', async () => {
    mockApi({
      'POST /store/lithophane/estimate/': apiError(400, 'bad_estimate', 'These figures do not fit this size', {
        volume_mm3: ['Not possible for 10 x 15 cm.'],
      }),
    })
    const err = await api.post('/store/lithophane/estimate/', { size: 1 }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).code).toBe('bad_estimate')
    expect(fieldErrors(err, 'volume_mm3')).toEqual(['Not possible for 10 x 15 cm.'])
    expect(errorMessage(err)).toBe('These figures do not fit this size')
  })

  it("shows the store's own messages, but not a browser error's", () => {
    expect(errorMessage(new Error('Online payment is not set up yet. Please contact us to order.')))
      .toBe('Online payment is not set up yet. Please contact us to order.')
    expect(errorMessage(new TypeError("Cannot read properties of undefined (reading 'x')")))
      .toBe('Something went wrong. Please try again.')
    expect(errorMessage(new Error(''))).toBe('Something went wrong. Please try again.')
  })

  it('reports an unreachable shop plainly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )
    const err = await api.get('/store/health/').catch((e: unknown) => e)
    expect((err as ApiError).code).toBe('network_error')
  })
})
