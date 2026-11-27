import { act, screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { api } from './api/client'
import { readToken } from './auth/storage'
import { apiError, mockApi } from './test/api'
import { OWNER, PRODUCTION, renderApp } from './test/render'

describe('login and session', () => {
  it('signs in, stores the token and shows the shell', async () => {
    const { calls } = mockApi({
      'POST /auth/login/': { body: { token: 'tok-1', role: 'Owner' } },
      'GET /me/': { body: OWNER },
    })
    const { user } = renderApp('/')
    await user.type(await screen.findByLabelText('Username'), 'owner')
    await user.type(screen.getByLabelText('Password'), 'secret')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('navigation', { name: 'Main' })).toBeInTheDocument()
    expect(screen.getByText('owner')).toBeInTheDocument()
    expect(readToken()).toBe('tok-1')
    const login = calls.find((c) => c.path === '/auth/login/')!
    expect(login.body).toEqual({ username: 'owner', password: 'secret' })
    expect(login.headers.Authorization).toBeUndefined()
    expect(calls.find((c) => c.path === '/me/')!.headers.Authorization).toBe('Token tok-1')
  })

  it('shows the API message for a bad login', async () => {
    mockApi({ 'POST /auth/login/': apiError(401, 'bad_credentials', 'Wrong username or password') })
    const { user } = renderApp('/')
    await user.type(await screen.findByLabelText('Username'), 'owner')
    await user.type(screen.getByLabelText('Password'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password')
    expect(readToken()).toBeNull()
  })

  it('checks a saved token on load and keeps the session', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION } })
    renderApp('/printers', { token: 'saved' })
    expect(await screen.findByRole('heading', { name: 'Printers' })).toBeInTheDocument()
    expect(screen.getByText('maker')).toBeInTheDocument()
  })

  it('drops a stale token and shows the login page', async () => {
    mockApi({ 'GET /me/': apiError(401, 'not_authenticated', 'Invalid token.') })
    renderApp('/batches', { token: 'stale' })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(readToken()).toBeNull()
  })

  it('keeps a saved token when the server cannot be reached, and retries', async () => {
    let up = false
    mockApi({
      'GET /me/': () => (up ? { body: OWNER } : apiError(502, 'error', 'Bad gateway')),
    })
    const { user } = renderApp('/', { token: 'saved' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Bad gateway')
    expect(readToken()).toBe('saved')
    up = true
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('navigation', { name: 'Main' })).toBeInTheDocument()
  })

  it('goes back to login when a later call gets 401', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /batches/': apiError(401, 'not_authenticated', 'Invalid token.'),
    })
    renderApp('/', { token: 'tok' })
    await screen.findByRole('navigation', { name: 'Main' })
    await act(async () => {
      await api.get('/batches/').catch(() => undefined)
    })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(readToken()).toBeNull()
  })

  it('returns to the page asked for after signing in', async () => {
    mockApi({
      'POST /auth/login/': { body: { token: 'tok-2', role: 'Production' } },
      'GET /me/': { body: PRODUCTION },
    })
    const { user } = renderApp('/spools')
    await user.type(await screen.findByLabelText('Username'), 'maker')
    await user.type(screen.getByLabelText('Password'), 'pw')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Spools' })).toBeInTheDocument()
  })

  it('signs out even when the logout call fails', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'POST /auth/logout/': apiError(500, 'error', 'Server error'),
    })
    const { user } = renderApp('/', { token: 'tok' })
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(readToken()).toBeNull()
  })
})

describe('roles', () => {
  it('gives the Owner and the Production Manager the menu', async () => {
    for (const me of [OWNER, PRODUCTION]) {
      mockApi({ 'GET /me/': { body: me } })
      const { unmount } = renderApp('/', { token: 'tok' })
      const nav = await screen.findByRole('navigation', { name: 'Main' })
      for (const label of ['Dashboard', 'Batches', 'Printers', 'Spools']) {
        expect(nav).toHaveTextContent(label)
      }
      unmount()
    }
  })

  it.each(['Packing', 'Support'])('shows %s the no-access page', async (role) => {
    mockApi({ 'GET /me/': { body: { id: 3, username: 'someone', role } } })
    renderApp('/', { token: 'tok' })
    expect(await screen.findByRole('heading', { name: 'No access yet' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Main' })).not.toBeInTheDocument()
    expect(screen.getByText(new RegExp(`The ${role} role`))).toBeInTheDocument()
  })

  it('opens the panel by permission, whatever the role is called', async () => {
    mockApi({
      'GET /me/': { body: { id: 4, username: 'viewer', role: 'Batch viewer', permissions: ['production.view_printbatch', 'catalog.view_product', 'catalog.view_printer'] } },
      'GET /batches/': { body: { count: 0, next: null, previous: null, results: [] } },
      'GET /printers/': { body: { count: 0, next: null, previous: null, results: [] } },
      'GET /products/': { body: { count: 0, next: null, previous: null, results: [] } },
    })
    renderApp('/batches', { token: 'tok' })
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(nav).toHaveTextContent('Batches')
    expect(nav).toHaveTextContent('Printers')
    expect(nav).not.toHaveTextContent('Spools')
    expect(await screen.findByRole('heading', { name: 'Batches' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Plan batch' })).not.toBeInTheDocument()
  })

  it('shows a no-access screen for a route the user lacks the permission for', async () => {
    mockApi({
      'GET /me/': { body: { id: 4, username: 'viewer', role: 'Batch viewer', permissions: ['production.view_printbatch', 'catalog.view_product', 'catalog.view_printer'] } },
    })
    renderApp('/spools', { token: 'tok' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
  })

  it('sends a signed-in user away from the login page', async () => {
    mockApi({ 'GET /me/': { body: OWNER } })
    renderApp('/login', { token: 'tok' })
    await waitFor(() => expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument())
  })
})
