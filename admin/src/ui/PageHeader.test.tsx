import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { PageHeader } from './Panel'

const at = (path: string, title: string, eyebrow?: string) =>
  render(<MemoryRouter initialEntries={[path]}><PageHeader title={title} eyebrow={eyebrow} /></MemoryRouter>)

describe('page header', () => {
  it("shows the page's menu group above the title", () => {
    at('/lithophane-sizes', 'Lithophane sizes')
    expect(screen.getByText('Lithophane')).toHaveClass('eyebrow')
  })

  it('finds the group of a page under an item, and skips an eyebrow equal to the title', () => {
    at('/batches/7', 'Batch MSM-1')
    expect(screen.getByText('Production')).toHaveClass('eyebrow')
  })

  it('takes an eyebrow given by the page, and leaves it out when equal to the title', () => {
    const { unmount } = at('/printers', 'Printers')
    expect(screen.queryByText('Printers', { selector: '.eyebrow' })).not.toBeInTheDocument()
    unmount()
    at('/orders/new', 'New order', 'Sales desk')
    expect(screen.getByText('Sales desk')).toHaveClass('eyebrow')
  })
})
