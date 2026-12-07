import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import App from '../../App'
import type { StoreHome } from '../../api/home'
import { apiError, mockApi } from '../../test/api'

const HOME: StoreHome = {
  featured: [
    { kind: 'honeycomb', id: 4, name: 'Lotus', description: '', image_url: '/media/a.jpg', from_price: '1899.00',
      style: 'line' },
    { kind: 'lithophane', id: 9, name: 'Starry night', description: '', image_url: '/media/b.png', from_price: '349.00' },
    { kind: 'honeycomb', id: 6, name: 'Rose', description: '', image_url: '/media/c.jpg', from_price: '2199.00',
      style: 'duo' },
  ],
  showcase: [
    { id: 1, title: 'Custom keychains', text: 'Your name, printed.', link: '/photo/lithophane', badge: 'new',
      image_url: '/media/k.png' },
    { id: 2, title: 'Kids’ toys', text: 'Fidget toys and puzzles.', link: null, badge: 'coming_soon', image_url: null },
  ],
}

beforeEach(() => {
  window.sessionStorage.clear()
  window.history.pushState(null, '', '/')
})

describe('home page', () => {
  it('shows the hero, Trending designs of both kinds, the photo products and the workshop', async () => {
    mockApi({ 'GET /store/home/': { body: HOME } })
    render(<App />)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('3D-printed gifts and decor')
    expect(within(screen.getByRole('navigation', { name: 'Shop' })).getByRole('link', { name: 'Home' }))
      .toHaveAttribute('aria-current', 'page')
    const trending = await screen.findByRole('list', { name: 'Trending designs' })
    const cards = within(trending).getAllByRole('link')
    expect(cards.map((a) => a.getAttribute('href')))
      .toEqual(['/designs/honeycomb/4', '/designs/lithophane?d=9', '/designs/honeycomb/6'])
    expect(cards[0]).toHaveTextContent('Line art') // a honeycomb design in line art (#311)
    expect(cards[0]).toHaveTextContent('from ₹1,899')
    expect(cards[1]).toHaveTextContent('Lithophane')
    expect(cards[2]).toHaveTextContent('Black & white') // a black & white design (#329)
    const photo = screen.getByRole('list', { name: 'Made from your photo' })
    expect(within(photo).getAllByRole('link').map((a) => a.getAttribute('href')))
      .toEqual(['/photo/lithophane', '/photo/honeycomb'])
    // the stand is optional (#341)
    expect(photo).toHaveTextContent('for the wall or with an optional desk stand')
    expect(photo).not.toHaveTextContent('on a desk stand')
    const workshop = screen.getByRole('list', { name: 'More from the workshop' })
    expect(within(workshop).getByRole('link', { name: /Custom keychains/ })).toHaveAttribute('href', '/photo/lithophane')
    // a card with no link is not a link, and says what is coming
    expect(within(workshop).getByText('Kids’ toys').closest('a')).toBeNull()
    expect(within(workshop).getByText('Coming soon')).toBeInTheDocument()
  })

  it('points back to an order under way in this tab', async () => {
    window.sessionStorage.setItem('msm.store.quote', JSON.stringify({ token: 'abc', sizeId: 2 }))
    mockApi({ 'GET /store/home/': { body: HOME } })
    render(<App />)
    const banner = screen.getByRole('region', { name: 'Your order so far' })
    expect(banner).toHaveTextContent('your lithophane under way')
    expect(within(banner).getByRole('link', { name: 'Continue' })).toHaveAttribute('href', '/photo/lithophane')
    await screen.findByRole('list', { name: 'Trending designs' })
  })

  it('a link to the page already open starts it afresh, without a second history entry', async () => {
    mockApi({ 'GET /store/home/': { body: HOME } })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('list', { name: 'Trending designs' })
    const before = window.history.length
    await user.click(within(screen.getByRole('navigation', { name: 'Shop' })).getByRole('link', { name: 'Home' }))
    expect(window.history.length).toBe(before)
    expect(screen.getByRole('main')).toHaveFocus()
  })

  it('leaves out Trending and the workshop when there is nothing to show', async () => {
    const { calls } = mockApi({ 'GET /store/home/': { body: { featured: [], showcase: [] } } })
    render(<App />)
    expect(await screen.findByRole('list', { name: 'Made from your photo' })).toBeInTheDocument()
    await screen.findByRole('heading', { name: 'How it works' })
    expect(calls.filter((c) => c.path !== '/store/cart/')).toHaveLength(1)  // the header's cart count aside
    expect(screen.queryByRole('heading', { name: 'Trending' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'More from the workshop' })).not.toBeInTheDocument()
  })

  it('says so and retries when the home page cannot load, the rest still there', async () => {
    let fail = true
    mockApi({ 'GET /store/home/': () => (fail ? apiError(503, 'error', 'Down') : { body: HOME }) })
    render(<App />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Made from your photo' })).toBeInTheDocument()
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Trending designs' })).toBeInTheDocument()
  })

  it('opens a page without a reload, and Back comes home again', async () => {
    mockApi({
      'GET /store/home/': { body: HOME },
      'GET /store/designs/?kind=honeycomb': { body: [] },
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('list', { name: 'Trending designs' })
    await user.click(screen.getByRole('link', { name: 'Shop ready-made designs' }))
    expect(window.location.pathname).toBe('/designs')
    expect(within(screen.getByRole('navigation', { name: 'Shop' })).getByRole('link', { name: 'Shop designs' }))
      .toHaveAttribute('aria-current', 'page')
    window.history.back()
    expect(await screen.findByRole('heading', { level: 1, name: /3D-printed gifts/ })).toBeInTheDocument()
  })
})
