import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { SizeOption } from '../../api/types'
import type { Stats } from '../../heightmap/geometry'
import { apiError, mockApi } from '../../test/api'
import { DEBOUNCE_MS, RETRY_AFTER_THROTTLE_MS } from './estimate'
import EstimatePanel from './EstimatePanel'

const SIZE: SizeOption = {
  id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait',
  min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '', addon_price: '0.00',
  from_price: '219.00',
}

const stats = (volume: number): Stats => ({
  volume_mm3: volume, max_thickness: 3, footprint: [100, 150], detail_mm: 7000,
})

describe('instant price', () => {
  it('asks once per pause in the changes, with the latest figures, and shows the estimate', async () => {
    const { calls } = mockApi({
      'POST /store/lithophane/estimate/': { body: { price: '349.00', eta_days: 7, currency: 'INR' } },
    })
    const { rerender } = render(<EstimatePanel size={SIZE} stats={stats(30000)} />)
    rerender(<EstimatePanel size={SIZE} stats={stats(31000)} />)
    rerender(<EstimatePanel size={SIZE} stats={stats(32000)} />) // three changes inside the pause
    expect(await screen.findByText('₹349')).toBeInTheDocument()
    expect(screen.getByText('Estimated')).toBeInTheDocument()
    expect(screen.getByText(/about 7 days/)).toBeInTheDocument()
    expect(calls).toHaveLength(1)
    expect(calls[0].body).toEqual({ size: 2, volume_mm3: 32000, detail_mm: 7000 })
  })

  it('shows nothing until there is a model', () => {
    const { calls } = mockApi({})
    const { container } = render(<EstimatePanel size={SIZE} stats={null} />)
    expect(container).toBeEmptyDOMElement()
    expect(calls).toHaveLength(0)
  })

  it.each([
    [apiError(429, 'throttled', 'Request was throttled.'), 'Lots of changes at once'],
    [apiError(400, 'bad_estimate', 'These figures do not fit this size'), 'We could not price this photo'],
    [apiError(409, 'store_not_configured', 'Choose the printer'), 'Prices are not available right now'],
  ])('explains a %s in plain words', async (reply, text) => {
    mockApi({ 'POST /store/lithophane/estimate/': reply })
    render(<EstimatePanel size={SIZE} stats={stats(30000)} />)
    expect(await screen.findByRole('alert')).toHaveTextContent(text)
  })

  it('explains a network failure', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => {
      throw new TypeError('Failed to fetch')
    }))
    render(<EstimatePanel size={SIZE} stats={stats(30000)} />)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('could not reach the shop'))
  })

  it('tries again by itself after being throttled', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let first = true
    const { calls } = mockApi({
      'POST /store/lithophane/estimate/': () => {
        if (first) {
          first = false
          return apiError(429, 'throttled', 'Request was throttled.')
        }
        return { body: { price: '349.00', eta_days: 7, currency: 'INR' } }
      },
    })
    render(<EstimatePanel size={SIZE} stats={stats(30000)} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Lots of changes')
    await vi.advanceTimersByTimeAsync(RETRY_AFTER_THROTTLE_MS + DEBOUNCE_MS + 50)
    expect(await screen.findByText('₹349')).toBeInTheDocument()
    expect(calls).toHaveLength(2)
    vi.useRealTimers()
  })
})

