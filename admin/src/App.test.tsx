import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'

describe('App', () => {
  it('shows the brand header', () => {
    render(<App />)
    expect(screen.getByText('Mr. ST Makes')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Production' })).toBeInTheDocument()
  })
})
