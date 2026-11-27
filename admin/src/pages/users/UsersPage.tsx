import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { RoleRow, StaffUser } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import { AddUserForm, ManageUser } from './UserForms'

type Open = { mode: 'add' } | { mode: 'manage'; id: number } | null

function fullName(u: StaffUser) {
  return [u.first_name, u.last_name].filter(Boolean).join(' ') || '—'
}

/** Staff logins: who can sign in, with which role. */
export default function UsersPage() {
  const me = useUser()
  const canAdd = can(me, PERM.addUser)
  const canChange = can(me, PERM.changeUser)
  const users = useApiData((signal) => api.getAll<StaffUser>('/users/', { signal }))
  const roles = useApiData((signal) => api.get<RoleRow[]>('/roles/', { signal }))
  const [open, setOpen] = useState<Open>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const managed = open?.mode === 'manage' ? users.data?.find((u) => u.id === open.id) : undefined
  // a superuser's login is changed by a superuser only (the API refuses others)
  const mayManage = (u: StaffUser) => !u.is_superuser || !!me.is_superuser

  function saved(u: StaffUser, message: string) {
    setNotice(message)
    setOpen(open?.mode === 'add' ? null : { mode: 'manage', id: u.id })
    users.reload()
    roles.reload()
  }

  const columns: Column<StaffUser>[] = [
    { key: 'username', header: 'Username', render: (u) => <strong>{u.username}</strong> },
    { key: 'name', header: 'Name', render: fullName },
    { key: 'role', header: 'Role', render: (u) => (u.is_superuser ? 'Owner (superuser)' : (u.role ?? 'No role')) },
    { key: 'active', header: 'Login', render: (u) => (u.is_active ? 'Active' : <span className="muted">Deactivated</span>) },
    { key: 'last', header: 'Last sign-in', render: (u) => formatDateTime(u.last_login) },
    {
      key: 'manage',
      header: '',
      render: (u) =>
        mayManage(u) ? (
          <button type="button" className="link-button" onClick={() => { setNotice(null); setOpen({ mode: 'manage', id: u.id }) }}>
            {canChange ? 'Manage' : 'View'}
            <span className="visually-hidden"> {u.username}</span>
          </button>
        ) : null,
    },
  ]

  return (
    <section>
      <PageHeader title="Users">
        {canAdd && !open && (
          <Button onClick={() => { setNotice(null); setOpen({ mode: 'add' }) }} disabled={!roles.data}>
            Add user
          </Button>
        )}
      </PageHeader>
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <ErrorBanner message={roles.error ? formErrorMessage(roles.error) : null} onRetry={roles.reload} />
      {open?.mode === 'add' && roles.data && (
        <AddUserForm roles={roles.data} onSaved={(u) => saved(u, `Added ${u.username} as ${u.role}.`)} onCancel={() => setOpen(null)} />
      )}
      {managed && roles.data && (
        <ManageUser
          key={`${managed.id}-${managed.is_active}`}
          user={managed}
          roles={roles.data}
          isSelf={managed.id === me.id}
          canChange={canChange}
          onSaved={saved}
          onClose={() => setOpen(null)}
        />
      )}
      <ErrorBanner message={users.error ? formErrorMessage(users.error) : null} onRetry={users.reload} />
      {users.loading && !users.data ? (
        <Loading label="Loading users" />
      ) : (
        <Table caption="Users" columns={columns} rows={users.data ?? []} rowKey={(u) => u.id} empty="No users yet." />
      )}
    </section>
  )
}
