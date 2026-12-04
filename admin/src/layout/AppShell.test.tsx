import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { mockApi } from '../test/api'
import { OWNER, renderApp } from '../test/render'

const PACKING = {
  id: 4, username: 'packer', role: 'Packing',
  permissions: ['catalog.view_product', 'sales.view_salesorder', 'fulfilment.view_shipment', 'honeycomb.view_framesize',
    'honeycomb.view_honeycombunit'],
}

const groupTitles = () =>
  [...screen.getByRole('navigation', { name: 'Main' }).querySelectorAll('.nav-group-title')].map((g) => g.textContent)

describe('the menu, grouped by tool', () => {
  it('shows every group to the Owner, in order, with short labels and full names', async () => {
    mockApi({ 'GET /me/': { body: OWNER } })
    renderApp('/settings', { token: 't' })
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(groupTitles()).toEqual(['Overview', 'Sales', 'Production', 'Inventory', 'Printers', 'Lithophane',
      'Honeycomb portrait', 'Reports', 'Admin'])
    // inside its group the label is short; the link's name still says which sizes
    const sizes = within(nav).getByRole('link', { name: 'Lithophane sizes' })
    expect(sizes).toHaveTextContent('Sizes')
    expect(within(nav).getByRole('link', { name: 'Honeycomb' })).toHaveTextContent('Pieces')
    expect(within(nav).getByRole('link', { name: 'Settings' })).toHaveClass('active')
  })

  it('leaves out a group with nothing the user may open', async () => {
    mockApi({ 'GET /me/': { body: PACKING } })
    renderApp('/orders', { token: 't' })
    await screen.findByRole('navigation', { name: 'Main' })
    expect(groupTitles()).toEqual(['Sales', 'Honeycomb portrait'])
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(within(nav).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/orders', '/honeycomb',
      '/frame-sizes'])
  })

  it('opens as a drawer from the menu button, and closes on Escape or a page', async () => {
    mockApi({ 'GET /me/': { body: OWNER } })
    const { user, container } = renderApp('/settings', { token: 't' })
    const toggle = await screen.findByRole('button', { name: 'Menu' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(container.querySelector('.app')).toHaveClass('nav-open')
    await user.keyboard('{Escape}')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Orders' }))
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    await user.click(screen.getByRole('button', { name: 'Close the menu' }))
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })
})
