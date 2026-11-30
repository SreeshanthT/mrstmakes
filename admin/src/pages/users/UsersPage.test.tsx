import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { RoleRow, StaffUser } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

function staff(over: Partial<StaffUser>): StaffUser {
  return {
    id: 5, username: 'anu', first_name: 'Anu', last_name: '', email: '', role: 'Production Manager', is_active: true,
    is_superuser: false, last_login: null, date_joined: '2026-01-10T04:30:00Z', ...over,
  }
}

const ME = staff({ id: 1, username: 'owner', first_name: '', role: 'Owner', is_superuser: true })
const ANU = staff({})
const ROLES: RoleRow[] = [
  { id: 1, name: 'Owner', users: 1, permissions: [] },
  { id: 2, name: 'Packing', users: 0, permissions: [] },
  { id: 3, name: 'Production Manager', users: 1, permissions: [] },
]

function server(extra: Record<string, unknown> = {}, me: object = OWNER) {
  let list = [ME, ANU]
  const replace = (u: StaffUser) => {
    list = list.map((x) => (x.id === u.id ? u : x))
    return { body: u }
  }
  return mockApi({
    'GET /me/': { body: me },
    'GET /users/': () => ({ body: page(list) }),
    'GET /roles/': { body: ROLES },
    'PATCH /users/5/': (c: Call) => replace({ ...ANU, ...(c.body as object) }),
    'POST /users/5/deactivate/': () => replace({ ...ANU, is_active: false }),
    'POST /users/5/set-password/': () => ({ body: ANU }),
    ...(extra as object),
  })
}

describe('users', () => {
  it('lists logins with their roles; the superuser is shown as the Owner', async () => {
    server()
    renderApp('/users', { token: 't' })
    const row = (await screen.findByText('anu', { selector: 'strong' })).closest('tr')!
    expect(within(row).getByText('Production Manager')).toBeInTheDocument()
    expect(screen.getByText('Owner (superuser)')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).toHaveTextContent('Users')
  })

  it('adds a user with a role, checking the two passwords first', async () => {
    const { calls } = server({
      'POST /users/': (c: Call) => ({ status: 201, body: staff({ id: 9, username: 'ben', role: (c.body as { role: string }).role }) }),
    })
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add user' }))
    const form = screen.getByRole('form', { name: 'Add user' })
    await user.type(within(form).getByLabelText('Username'), ' ben ')
    await user.selectOptions(within(form).getByLabelText('Role'), 'Packing')
    await user.type(within(form).getByLabelText('Password'), 'Kerala-prints-2026')
    await user.type(within(form).getByLabelText('Password again'), 'other')
    await user.click(within(form).getByRole('button', { name: 'Add user' }))
    expect(within(form).getByText('The two passwords do not match.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.clear(within(form).getByLabelText('Password again'))
    await user.type(within(form).getByLabelText('Password again'), 'Kerala-prints-2026')
    await user.click(within(form).getByRole('button', { name: 'Add user' }))
    expect(await screen.findByText('Added ben as Packing.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      username: 'ben', first_name: '', last_name: '', email: '', role: 'Packing', password: 'Kerala-prints-2026',
    })
  })

  it('shows API errors under the fields of the add form', async () => {
    server({
      'POST /users/': apiError(400, 'validation_error', 'The password is not strong enough', {
        password: ['This password is too short.'],
      }),
    })
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add user' }))
    const form = screen.getByRole('form', { name: 'Add user' })
    await user.type(within(form).getByLabelText('Username'), 'ben')
    await user.selectOptions(within(form).getByLabelText('Role'), 'Packing')
    await user.type(within(form).getByLabelText('Password'), 'short')
    await user.type(within(form).getByLabelText('Password again'), 'short')
    await user.click(within(form).getByRole('button', { name: 'Add user' }))
    expect(await within(form).findByText('This password is too short.')).toBeInTheDocument()
  })

  it('changes a role, sets a password and deactivates after confirming', async () => {
    const { calls } = server()
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Manage anu' }))
    const details = screen.getByRole('form', { name: 'Details and role' })
    await user.selectOptions(within(details).getByLabelText('Role'), 'Packing')
    await user.click(within(details).getByRole('button', { name: 'Save details' }))
    expect(await screen.findByText('Saved anu.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ role: 'Packing' })

    const pw = screen.getByRole('form', { name: 'New password' })
    await user.type(within(pw).getByLabelText('New password'), 'Fresh-pass-2026')
    await user.type(within(pw).getByLabelText('New password again'), 'Fresh-pass-2026')
    await user.click(within(pw).getByRole('button', { name: 'Set password' }))
    expect(await screen.findByText(/New password set for anu/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Deactivate login' }))
    expect(calls.some((c) => c.path.endsWith('/deactivate/'))).toBe(false)
    await user.click(screen.getByRole('button', { name: 'Yes, deactivate' }))
    expect(await screen.findByText('anu is deactivated.')).toBeInTheDocument()
    expect(within(screen.getByText('anu', { selector: 'strong' }).closest('tr')!).getByText('Deactivated')).toBeInTheDocument()
  })

  it('does not offer role change or deactivate on your own login', async () => {
    const second = { ...OWNER, id: 5, username: 'anu', is_superuser: false }
    server({}, second)
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Manage anu' }))
    expect(screen.getByLabelText('Role')).toBeDisabled()
    expect(screen.getByText('You cannot change your own role.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Deactivate login' })).not.toBeInTheDocument()
  })

  it('lets only a superuser manage a superuser, and never their role', async () => {
    server({}, { ...OWNER, id: 5, username: 'anu', is_superuser: false })
    const { unmount } = renderApp('/users', { token: 't' })
    await screen.findByRole('button', { name: 'Manage anu' })
    expect(screen.queryByRole('button', { name: 'Manage owner' })).not.toBeInTheDocument()
    unmount()

    const second = staff({ id: 7, username: 'boss2', role: 'Owner', is_superuser: true })
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /users/': { body: page([ME, second]) },
      'GET /roles/': { body: ROLES },
    })
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Manage boss2' }))
    expect(screen.getByLabelText('Role')).toBeDisabled()
    expect(screen.getByText(/Superusers are changed in Django admin/)).toBeInTheDocument()
  })

  it('clears the password fields after a password is set', async () => {
    server()
    const { user } = renderApp('/users', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Manage anu' }))
    const pw = screen.getByRole('form', { name: 'New password' })
    await user.type(within(pw).getByLabelText('New password'), 'Fresh-pass-2026')
    await user.type(within(pw).getByLabelText('New password again'), 'Fresh-pass-2026')
    await user.click(within(pw).getByRole('button', { name: 'Set password' }))
    await screen.findByText(/New password set for anu/)
    expect(within(pw).getByLabelText('New password')).toHaveValue('')
    expect(within(pw).getByRole('button', { name: 'Set password' })).toBeDisabled()
  })

  it('is not offered to the Production Manager', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: PRODUCTION } })
    renderApp('/users', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).not.toHaveTextContent('Users')
    expect(calls.some((c) => c.path === '/users/')).toBe(false)
  })
})
