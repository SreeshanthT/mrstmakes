import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { ProfileDefaults, ProfileFields, SlicerProfile } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import DefaultsPanel from './DefaultsPanel'
import ImportPreset from './ImportPreset'
import ProfileForm from './ProfileForm'

type Editing = { mode: 'add' } | { mode: 'edit'; profile: SlicerProfile } | { mode: 'import' } | null

interface ProfilesData {
  profiles: SlicerProfile[]
  fields: ProfileFields
  defaults: ProfileDefaults
}

async function loadProfiles(signal: AbortSignal): Promise<ProfilesData> {
  const [profiles, fields, defaults] = await Promise.all([
    api.get<SlicerProfile[]>('/slicer-profiles/', { signal }),
    api.get<ProfileFields>('/slicer-profiles/fields/', { signal }),
    api.get<ProfileDefaults>('/slicer-profiles/defaults/', { signal }),
  ])
  return { profiles, fields, defaults }
}

const KINDS = { machine: 'Machine', process: 'Process', filament: 'Filament' } as const

/**
 * Print profiles: the slicer settings quotes, design slices and test slices are sliced with, kept as versions
 * like Bambu Studio presets (Owner and Production Manager).
 */
export default function PrintProfilesPage() {
  const user = useUser()
  const mayAdd = can(user, PERM.addProfile)
  const mayChange = can(user, PERM.changeProfile)
  const { data, error, loading, reload } = useApiData(loadProfiles)
  const [editing, setEditing] = useState<Editing>(null)
  const [defaultsSaved, setDefaultsSaved] = useState(false)

  const columns: Column<SlicerProfile>[] = [
    {
      key: 'name',
      header: 'Name',
      render: (p) => (
        <>
          {p.name}
          {!p.active && <span className="badge">Inactive</span>}
        </>
      ),
    },
    { key: 'kind', header: 'Kind', render: (p) => KINDS[p.kind] },
    { key: 'base', header: 'Based on', render: (p) => p.base_preset },
    {
      key: 'version',
      header: 'Version',
      render: (p) => (p.current ? `v${p.current.number} · ${Object.keys(p.current.overrides).length} changed` : '—'),
    },
    {
      key: 'edit',
      header: '',
      render: (p) => (
        <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', profile: p })}>
          {mayChange ? 'Edit' : 'View'}
          <span className="visually-hidden"> {p.name}</span>
        </button>
      ),
    },
  ]

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Print profiles">
        {!editing && mayAdd && (
          <>
            <Button onClick={() => setEditing({ mode: 'add' })}>Add profile</Button>
            <Button variant="secondary" onClick={() => setEditing({ mode: 'import' })}>
              Import from Bambu Studio
            </Button>
          </>
        )}
      </PageHeader>
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {data && editing?.mode === 'import' && <ImportPreset onDone={reload} onCancel={() => setEditing(null)} />}
      {data && (editing?.mode === 'add' || editing?.mode === 'edit') && (
        <ProfileForm
          key={editing.mode === 'edit' ? editing.profile.id : 'new'}
          profile={editing.mode === 'edit' ? editing.profile : undefined}
          fields={data.fields}
          mayChange={editing.mode === 'add' ? mayAdd : mayChange}
          onSaved={saved}
          onCancel={() => setEditing(null)}
        />
      )}
      {loading && !data ? (
        <Loading label="Loading print profiles" />
      ) : (
        data && (
          <>
            <Table caption="Print profiles" columns={columns} rows={data.profiles} rowKey={(p) => p.id} empty="No profiles yet." />
            <DefaultsPanel
              // a reload with someone else's change starts the pickers over from the stored defaults
              key={JSON.stringify(data.defaults)}
              defaults={data.defaults}
              profiles={data.profiles}
              mayChange={mayChange}
              saved={defaultsSaved}
              onChange={() => setDefaultsSaved(false)}
              onSaved={() => {
                setDefaultsSaved(true)
                reload()
              }}
            />
          </>
        )
      )}
    </section>
  )
}
