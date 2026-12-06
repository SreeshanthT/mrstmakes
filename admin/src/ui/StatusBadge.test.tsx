import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { StatusBadge } from './StatusBadge'
import { toneOf } from './statusTone'

describe('status badges', () => {
  it('put each status in its family', () => {
    expect(['delivered', 'paid', 'qc_done', 'built'].map(toneOf)).toEqual(['ok', 'ok', 'ok', 'ok'])
    expect(['new', 'awaiting_build', 'pricing'].map(toneOf)).toEqual(['warn', 'warn', 'warn'])
    expect(['failed', 'cancelled', 'RTO'].map(toneOf)).toEqual(['bad', 'bad', 'bad'])
    expect(['printing', 'in_production'].map(toneOf)).toEqual(['info', 'info'])
    expect(toneOf('something_else')).toBe('neutral')
  })

  it('shows the word and keeps its own class', () => {
    render(<StatusBadge status="in_production" />)
    const badge = screen.getByText('in production')
    expect(badge).toHaveClass('badge', 'badge-in_production', 'tone-info')
  })
})
