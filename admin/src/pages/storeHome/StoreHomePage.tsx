import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { ShowcaseItem } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'

const FIELDS = ['title', 'text', 'link', 'badge', 'sort', 'active']
const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const BADGES: Record<ShowcaseItem['badge'], string> = { none: 'None', new: 'New', coming_soon: 'Coming soon' }

interface Values {
  title: string
  text: string
  link: string
  badge: ShowcaseItem['badge']
  sort: string
  active: boolean
}

/** Add a card, or edit one: words, link, badge, position, active, and its picture. */
function ShowcaseForm({ item, onSaved, onPartlySaved, onCancel }: {
  item?: ShowcaseItem
  onSaved: () => void
  /** the card is saved but its picture is not: the list shows the card, the form stays to try the picture */
  onPartlySaved: () => void
  onCancel: () => void
}) {
  const [values, setValues] = useState<Values>({
    title: item?.title ?? '', text: item?.text ?? '', link: item?.link ?? '', badge: item?.badge ?? 'none',
    sort: String(item?.sort ?? 0), active: item?.active ?? true,
  })
  const [file, setFile] = useState<File | null>(null)
  // once saved, a retry edits that card: a failed picture upload never makes a second one
  const [savedId, setSavedId] = useState<number | null>(item?.id ?? null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const badFile = !!file && !IMAGE_TYPES.includes(file.type)

  async function uploadPicture(id: number, picture: File) {
    const started = await api.post<ShowcaseItem & { upload_url: string }>(`/store-showcase/${id}/image/`,
      { content_type: picture.type })
    try {
      await api.putFile(started.upload_url, picture, picture.type)
    } catch {
      throw new ApiError(0, 'upload_failed', 'The card is saved, but the picture did not upload. Try it again.')
    }
    await api.post(`/store-showcase/${id}/image/confirm/`)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const body = { ...values, title: values.title.trim(), text: values.text.trim(), link: values.link.trim(),
      sort: values.sort.trim() === '' ? 0 : values.sort.trim() }
    let id = savedId
    try {
      const saved = id !== null ? await api.patch<ShowcaseItem>(`/store-showcase/${id}/`, body)
        : await api.post<ShowcaseItem>('/store-showcase/', body)
      id = saved.id
      setSavedId(id)
      if (file) {
        try {
          await uploadPicture(id, file)
        } catch (err) {
          onPartlySaved()
          throw err
        }
      }
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={item ? `Edit ${item.title}` : 'Add a card'}>
      <form onSubmit={(e) => void submit(e)} noValidate>
        <ErrorBanner message={formErrorMessage(error, FIELDS)} />
        <div className="form-grid">
          <Field label="Title" errors={fieldErrors(error, 'title')} hint="e.g. Custom keychains">
            <input value={values.title} maxLength={80} required onChange={(e) => setValues({ ...values, title: e.target.value })} />
          </Field>
          <Field label="Text" errors={fieldErrors(error, 'text')} hint="One or two short lines.">
            <textarea value={values.text} maxLength={300} rows={2} onChange={(e) => setValues({ ...values, text: e.target.value })} />
          </Field>
          <Field label="Link" errors={fieldErrors(error, 'link')}
            hint="A page in the store, e.g. /photo/honeycomb or /designs. Leave empty for no link.">
            <input value={values.link} maxLength={200} placeholder="/designs"
              onChange={(e) => setValues({ ...values, link: e.target.value })} />
          </Field>
          <Field label="Badge" errors={fieldErrors(error, 'badge')}>
            <select value={values.badge} onChange={(e) => setValues({ ...values, badge: e.target.value as Values['badge'] })}>
              {Object.entries(BADGES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </Field>
          <Field label="Position" errors={fieldErrors(error, 'sort')} hint="1 comes first; 0 means no position (after the numbered ones).">
            <input type="number" min={0} inputMode="numeric" value={values.sort}
              onChange={(e) => setValues({ ...values, sort: e.target.value })} />
          </Field>
          <Field label="Picture" errors={badFile ? ['Choose a JPEG, PNG or WebP image.'] : []}
            hint={item?.image_url ? 'Choose a file to replace the current picture.' : 'Optional.'}>
            <input type="file" accept={IMAGE_TYPES.join(',')} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </Field>
        </div>
        <label className="checkbox">
          <input type="checkbox" checked={values.active} onChange={(e) => setValues({ ...values, active: e.target.checked })} />
          Shown on the home page
        </label>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!values.title.trim() || badFile}>Save card</Button>
          <Button type="button" variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
      </form>
    </Panel>
  )
}

type Editing = { mode: 'add' } | { mode: 'edit'; item: ShowcaseItem } | null

/** The store home page's "More from the workshop" cards (docs/06 "/store-showcase/"). The Trending row is chosen
 * on each design's own page. */
export default function StoreHomePage() {
  const user = useUser()
  const mayAdd = can(user, PERM.addShowcase)
  const mayChange = can(user, PERM.changeShowcase)
  const { data, error, loading, reload } = useApiData((signal) => api.getAll<ShowcaseItem>('/store-showcase/', { signal }))
  const [editing, setEditing] = useState<Editing>(null)

  const columns: Column<ShowcaseItem>[] = [
    {
      key: 'image', header: 'Picture',
      render: (c) => (c.image_url ? <img className="design-thumb" src={c.image_url} alt="" /> : <span className="muted">None</span>),
    },
    {
      key: 'title', header: 'Card',
      render: (c) => (
        <>
          <strong>{c.title}</strong>
          {c.text && <span className="muted"> {c.text}</span>}
        </>
      ),
    },
    { key: 'badge', header: 'Badge', render: (c) => (c.badge === 'none' ? '—' : BADGES[c.badge]) },
    { key: 'link', header: 'Link', render: (c) => c.link || '—' },
    { key: 'sort', header: 'Position', align: 'right', render: (c) => c.sort || '—' },
    { key: 'active', header: 'On the home page', render: (c) => (c.active ? 'Shown' : 'Hidden') },
  ]
  if (mayChange) {
    columns.push({
      key: 'edit', header: 'Edit',
      render: (c) => (
        <Button variant="secondary" className="btn-small" onClick={() => setEditing({ mode: 'edit', item: c })}>
          Edit<span className="visually-hidden"> {c.title}</span>
        </Button>
      ),
    })
  }

  return (
    <>
      <PageHeader title="Store home page">
        {mayAdd && !editing && <Button onClick={() => setEditing({ mode: 'add' })}>Add a card</Button>}
      </PageHeader>
      <p className="muted">
        The home page shows the Trending designs, then these cards: custom printables, product lines coming soon and
        anything else worth a look. Trending designs are chosen on each design's page
        in <Link to="/designs">Ready-made designs</Link>.
      </p>
      {editing && (
        <ShowcaseForm key={editing.mode === 'edit' ? editing.item.id : 'new'}
          item={editing.mode === 'edit' ? editing.item : undefined}
          onSaved={() => {
            setEditing(null)
            reload()
          }}
          onPartlySaved={reload}
          onCancel={() => setEditing(null)} />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading />
      ) : (
        <Table caption="Workshop cards" columns={columns} rows={data ?? []} rowKey={(c) => c.id}
          empty="No cards yet. Add one for custom printables or a product line coming soon." />
      )}
    </>
  )
}
