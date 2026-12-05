import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ShowcaseItem } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const TOYS: ShowcaseItem = {
  id: 2, title: 'Kids’ toys', text: 'Fidget toys, coming this summer.', link: '', badge: 'coming_soon', sort: 1,
  active: true, image_url: 'https://files.test/toys.png', created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
}

describe('store home page cards', () => {
  it('lists the cards under Store in the menu', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /store-showcase/': { body: page([TOYS]) } })
    renderApp('/store-home', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Workshop cards' })
    const row = within(table).getByText('Kids’ toys', { selector: 'strong' }).closest('tr')!
    expect(row).toHaveTextContent('Coming soon')
    expect(row).toHaveTextContent('Shown')
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Store home page' }))
      .toHaveClass('active')
  })

  it('adds a card with a picture: save, link, PUT, confirm', async () => {
    let cards: ShowcaseItem[] = []
    const { calls } = mockApi({
        'GET /me/': { body: OWNER },
        'GET /store-showcase/': () => ({ body: page(cards) }),
        'POST /store-showcase/': (c: Call) => {
          cards = [{ ...TOYS, id: 5, ...(c.body as object), image_url: null } as ShowcaseItem]
          return { status: 201, body: cards[0] }
        },
        'POST /store-showcase/5/image/': { body: { ...TOYS, id: 5, upload_url: '/media/store/showcase/5/a.png?t=1' } },
        'PUT /media/store/showcase/5/a.png': { status: 200 },
        'POST /store-showcase/5/image/confirm/': { body: { ...TOYS, id: 5 } },
    })
    const { user } = renderApp('/store-home', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add a card' }))
    await user.type(screen.getByLabelText('Title'), 'Custom keychains')
    await user.type(screen.getByLabelText('Link'), '/photo/lithophane')
    await user.selectOptions(screen.getByLabelText('Badge'), 'new')
    await user.upload(screen.getByLabelText('Picture'), new File(['png'], 'k.png', { type: 'image/png' }))
    await user.click(screen.getByRole('button', { name: 'Save card' }))
    expect(await screen.findByText('Custom keychains', { selector: 'strong' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST' && c.path === '/store-showcase/')!.body).toEqual({
      title: 'Custom keychains', text: '', link: '/photo/lithophane', badge: 'new', sort: '0', active: true,
    })
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(expect.arrayContaining([
      'POST /store-showcase/5/image/', 'PUT /media/store/showcase/5/a.png', 'POST /store-showcase/5/image/confirm/']))
  })

  it('edits a card and shows why a link was refused', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /store-showcase/': { body: page([TOYS]) },
      'PATCH /store-showcase/2/': (c: Call) => ((c.body as { link: string }).link.startsWith('http')
        ? apiError(400, 'validation_error', 'Some inputs are not valid',
          { link: ['Use a path in the store, e.g. /photo/honeycomb, or leave it empty.'] })
        : { body: { ...TOYS, ...(c.body as object) } }),
    })
    const { user } = renderApp('/store-home', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit Kids’ toys' }))
    await user.type(screen.getByLabelText('Link'), 'https://elsewhere.example')
    await user.click(screen.getByRole('button', { name: 'Save card' }))
    expect(await screen.findByText(/Use a path in the store/)).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Link'))
    await user.type(screen.getByLabelText('Link'), '/designs')
    await user.click(screen.getByRole('checkbox', { name: 'Shown on the home page' }))
    await user.click(screen.getByRole('button', { name: 'Save card' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Save card' })).not.toBeInTheDocument())
    expect(calls.filter((c) => c.method === 'PATCH').at(-1)!.body).toMatchObject({ link: '/designs', active: false })
  })

  it('retries a failed picture on the card already saved, never making a second one', async () => {
    let cards: ShowcaseItem[] = []
    let putOk = false
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /store-showcase/': () => ({ body: page(cards) }),
      'POST /store-showcase/': (c: Call) => {
        cards = [{ ...TOYS, id: 5, ...(c.body as object), image_url: null } as ShowcaseItem]
        return { status: 201, body: cards[0] }
      },
      'PATCH /store-showcase/5/': (c: Call) => ({ body: { ...cards[0], ...(c.body as object) } }),
      'POST /store-showcase/5/image/': { body: { ...TOYS, id: 5, upload_url: '/media/store/showcase/5/a.png?t=1' } },
      'PUT /media/store/showcase/5/a.png': () => (putOk ? { status: 200 } : { status: 500 }),
      'POST /store-showcase/5/image/confirm/': { body: { ...TOYS, id: 5 } },
    })
    const { user } = renderApp('/store-home', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add a card' }))
    await user.type(screen.getByLabelText('Title'), 'Keychains')
    await user.upload(screen.getByLabelText('Picture'), new File(['png'], 'k.png', { type: 'image/png' }))
    await user.click(screen.getByRole('button', { name: 'Save card' }))
    expect(await screen.findByText(/the picture did not upload/)).toBeInTheDocument()
    expect(await screen.findByText('Keychains', { selector: 'strong' })).toBeInTheDocument() // the list shows it
    putOk = true
    await user.click(screen.getByRole('button', { name: 'Save card' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Save card' })).not.toBeInTheDocument())
    expect(calls.filter((c) => c.method === 'POST' && c.path === '/store-showcase/')).toHaveLength(1)
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(1)
  })

  it('shows the cards without add or edit to staff who may only look', async () => {
    mockApi({
      'GET /me/': { body: { ...PRODUCTION, permissions: [...PRODUCTION.permissions, 'store.view_storeshowcase'] } },
      'GET /store-showcase/': { body: page([TOYS]) },
    })
    renderApp('/store-home', { token: 't' })
    expect(await screen.findByText('Kids’ toys', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add a card' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Edit/ })).not.toBeInTheDocument()
  })

  it('is the Owner’s: other roles get no menu item and no access', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION } })
    renderApp('/store-home', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Store home page' }))
      .not.toBeInTheDocument()
  })
})
