import { screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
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
      'Honeycomb portrait', 'Store', 'Reports', 'Admin'])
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
    expect(within(nav).getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual(['/orders', '/shipments',
      '/honeycomb', '/frame-sizes'])
  })

  it('opens as a drawer from the menu button, and closes on Escape or a page', async () => {
    mockApi({ 'GET /me/': { body: OWNER } })
    const { user, container } = renderApp('/settings', { token: 't' })
    const toggle = await screen.findByRole('button', { name: 'Menu' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(container.querySelector('.app')).toHaveClass('nav-open')
    // focus goes into the drawer, and back to the button when it closes
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Dashboard' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(toggle).toHaveFocus()
    await user.click(toggle)
    await user.click(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Orders' }))
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    await user.click(screen.getByRole('button', { name: 'Close the menu' }))
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })

  it('folds to an icon rail and remembers it, the labels kept for screen readers', async () => {
    window.localStorage.removeItem('mstmakes.admin.navCollapsed')
    mockApi({ 'GET /me/': { body: OWNER } })
    const { user, container, unmount } = renderApp('/orders', { token: 't' })
    const fold = await screen.findByRole('button', { name: 'Fold the menu' })
    expect(fold).toHaveAttribute('aria-pressed', 'false')
    await user.click(fold)
    expect(fold).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('.app')).toHaveClass('nav-collapsed')
    const orders = within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Orders' })
    expect(orders).toHaveAttribute('title', 'Orders')
    unmount()
    // the next visit starts folded
    mockApi({ 'GET /me/': { body: OWNER } })
    const again = renderApp('/orders', { token: 't' })
    expect(await screen.findByRole('button', { name: 'Fold the menu' })).toHaveAttribute('aria-pressed', 'true')
    await again.user.click(screen.getByRole('button', { name: 'Fold the menu' }))
    expect(window.localStorage.getItem('mstmakes.admin.navCollapsed')).toBe('0')
  })

  it('starts open and still folds when the browser blocks storage', async () => {
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked') })
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
    try {
      mockApi({ 'GET /me/': { body: OWNER } })
      const { user } = renderApp('/orders', { token: 't' })
      const fold = await screen.findByRole('button', { name: 'Fold the menu' })
      expect(fold).toHaveAttribute('aria-pressed', 'false')
      await user.click(fold)
      expect(fold).toHaveAttribute('aria-pressed', 'true')
    } finally {
      get.mockRestore()
      set.mockRestore()
    }
  })

  it('shows where you are, and the user with Sign out, in the top bar', async () => {
    mockApi({ 'GET /me/': { body: OWNER } })
    renderApp('/lithophane-sizes', { token: 't' })
    const crumbs = await screen.findByRole('navigation', { name: 'You are here' })
    expect(crumbs).toHaveTextContent('Lithophane/Lithophane sizes')
    expect(within(crumbs).getByText('Lithophane sizes')).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })
})
