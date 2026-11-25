import { describe, expect, it } from 'vitest'
import { formatDuration } from './format'

describe('formatDuration', () => {
  const now = new Date('2026-11-25T10:00:00Z')

  it('shows hours and minutes, or minutes alone under an hour', () => {
    expect(formatDuration('2026-11-25T07:50:00Z', now)).toBe('2 h 10 min')
    expect(formatDuration('2026-11-25T09:25:00Z', now)).toBe('35 min')
    expect(formatDuration('2026-11-25T10:00:00Z', now)).toBe('0 min')
  })

  it('never goes below zero and copes with a missing or bad start', () => {
    expect(formatDuration('2026-11-25T11:00:00Z', now)).toBe('0 min')
    expect(formatDuration(null, now)).toBe('—')
    expect(formatDuration('not a date', now)).toBe('—')
  })
})
