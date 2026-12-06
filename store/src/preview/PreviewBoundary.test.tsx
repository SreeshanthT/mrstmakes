import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import PreviewBoundary from './PreviewBoundary'

function Broken(): never {
  throw new Error('chunk failed to load')
}

describe('preview boundary', () => {
  it('shows a note instead of blanking the page when the preview fails', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {}) // React logs the caught error
    render(
      <div>
        <p>Your photo</p>
        <PreviewBoundary>
          <Broken />
        </PreviewBoundary>
      </div>,
    )
    expect(screen.getByText('Your photo')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('3D preview could not load')
  })
})
