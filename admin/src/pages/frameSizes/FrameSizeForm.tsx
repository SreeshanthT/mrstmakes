import { Link } from 'react-router'
import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { FrameSize, Product, SlicerProfile } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { Panel } from '../../ui/Panel'
import BomEditor from '../bom/BomEditor'
import FrameTestSlice from './FrameTestSlice'
import { SHAPES, STYLES } from './shapes'

const TEXT_FIELDS = [
  'name', 'style', 'stand_portrait', 'stand_landscape', 'shape', 'art_width_mm', 'art_height_mm', 'frame_width_mm', 'addon_name', 'product',
  'sort_order', 'process_profile', 'filament_profile', 'white_filament_profile',
] as const
type Name = (typeof TEXT_FIELDS)[number]
type Flag = 'allow_portrait' | 'allow_landscape' | 'active'
type Values = Record<Name, string> & Record<Flag, boolean>
const ALL_FIELDS = [...TEXT_FIELDS, 'allow_portrait', 'allow_landscape', 'active']

function initial(s?: FrameSize): Values {
  return {
    name: s?.name ?? '',
    style: s?.style ?? 'honeycomb',
    stand_portrait: s?.stand_portrait ? String(s.stand_portrait) : '',
    stand_landscape: s?.stand_landscape ? String(s.stand_landscape) : '',
    shape: s?.shape ?? 'rect',
    art_width_mm: s?.art_width_mm ?? '',
    art_height_mm: s?.art_height_mm ?? '',
    frame_width_mm: s?.frame_width_mm ?? '12.0',
    addon_name: s?.addon_name ?? '',
    product: s ? String(s.product) : '',
    sort_order: String(s?.sort_order ?? 0),
    process_profile: s?.process_profile ? String(s.process_profile) : '',
    filament_profile: s?.filament_profile ? String(s.filament_profile) : '',
    white_filament_profile: s?.white_filament_profile ? String(s.white_filament_profile) : '',
    allow_portrait: s?.allow_portrait ?? true,
    allow_landscape: s?.allow_landscape ?? true,
    active: s?.active ?? true,
  }
}

/** The checks the panel can make before sending; the API (and the engine's printer check) has the last word. */
function localErrors(v: Values): Partial<Record<string, string[]>> {
  const errors: Partial<Record<string, string[]>> = {}
  const num = (s: string) => (s.trim() === '' ? NaN : Number(s))
  if (!v.name.trim()) errors.name = ['Give the size a name.']
  if (!(num(v.art_width_mm) > 0)) errors.art_width_mm = ['More than 0.']
  if (!(num(v.art_height_mm) > 0)) errors.art_height_mm = ['More than 0.']
  if (!(num(v.frame_width_mm) > 0)) errors.frame_width_mm = ['More than 0.']
  if (!v.allow_portrait && !v.allow_landscape) errors.allow_portrait = ['Offer at least one orientation.']
  if (!v.product) errors.product = ['Choose the honeycomb product this size is sold as.']
  return errors
}

/**
 * Add or edit a honeycomb frame size (Owner, Production Manager). There is no fixed price: each piece is priced
 * from its own slice, plus the add-on. A size is never deleted: untick Active to take it off the store.
 */
/** The frame's desk stands (#336): stocked accessory products, one per orientation, and the button that makes them
 * (their STLs are made from the frame on the honeycomb worker). */
function Stands({ size, canEdit, onMade }: { size: FrameSize; canEdit: boolean; onMade?: (answer: FrameSize) => void }) {
  const [stands, setStands] = useState(size.stands ?? [])
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  // an orientation without a stand, or a stand whose STL build failed: the button makes (or builds) it
  const missing = size.orientations.some((o) => !stands.some((st) => st.orient === o.orient && st.has_stl))

  async function make() {
    setBusy(true)
    setError(null)
    try {
      const answer = await api.post<FrameSize>(`/honeycomb/frame-sizes/${size.id}/make-stands/`)
      setStands(answer.stands)
      onMade?.(answer)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Desk stands" className="test-slice">
      <h3>Desk stands</h3>
      <p className="muted">Sold with any piece of this frame as an option, while in stock, and on their own.</p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {stands.length === 0 ? <p className="muted">No stand yet.</p> : (
        <ul className="plain-list">
          {stands.map((st) => (
            <li key={st.orient}>
              {st.orient}: <Link to={`/products/${st.product}`}>{st.sku} {st.name}</Link>
              {!st.has_stl && <span className="muted"> (STL being made)</span>}
            </li>
          ))}
        </ul>
      )}
      {canEdit && missing && <Button variant="secondary" busy={busy} onClick={() => void make()}>Make the stand products</Button>}
    </section>
  )
}

export default function FrameSizeForm({
  size,
  products,
  accessories = [],
  profiles,
  onSaved,
  onCancel,
  onBomChanged,
}: {
  size?: FrameSize
  products: Product[]
  /** stocked accessory products, for the stand pickers (#336) */
  accessories?: Product[]
  /** print profiles to choose from; undefined hides the pickers (no right to see profiles) */
  profiles?: SlicerProfile[]
  onSaved: () => void
  onCancel: () => void
  /** the bill of materials changed: the list's parts cost is stale */
  onBomChanged?: () => void
}) {
  const user = useUser()
  const [values, setValues] = useState<Values>(() => initial(size))
  const [local, setLocal] = useState<Partial<Record<string, string[]>>>({})
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: Name) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setValues((v) => ({ ...v, [name]: e.target.value }))
  const flag = (name: Flag) => (e: ChangeEvent<HTMLInputElement>) =>
    setValues((v) => ({ ...v, [name]: e.target.checked }))
  const errors = (name: string) => local[name] ?? fieldErrors(error, name)
  // equal sides: one piece, offered upright only (FrameSize.is_round)
  const round = Math.abs(Number(values.art_width_mm) - Number(values.art_height_mm)) < 0.5

  async function submit(event: FormEvent) {
    event.preventDefault()
    const found = localErrors(values)
    setLocal(found)
    setError(null)
    if (Object.keys(found).length) return
    setBusy(true)
    const tidy: Values = {
      ...values,
      name: values.name.trim(),
      addon_name: values.addon_name.trim(),
      sort_order: values.sort_order.trim() || '0',
    }
    // an edit sends only what changed, so it never writes back someone else's change made meanwhile
    const before = initial(size)
    // a new size sends a profile only when one is chosen: none means the honeycomb default
    const keys = (Object.keys(tidy) as (keyof Values)[]).filter((k) =>
      size ? tidy[k] !== before[k]
        : !(['process_profile', 'filament_profile', 'white_filament_profile', 'stand_portrait', 'stand_landscape']
          .includes(k)) || tidy[k] !== '',
    )
    const asId = (v: string) => (v === '' ? null : Number(v))
    const ids: (keyof Values)[] = ['product', 'process_profile', 'filament_profile', 'white_filament_profile',
      'stand_portrait', 'stand_landscape']
    const body = Object.fromEntries(keys.map((k) => [k, ids.includes(k) ? asId(tidy[k] as string) : tidy[k]]))
    try {
      if (size) {
        if (keys.length) await api.patch(`/honeycomb/frame-sizes/${size.id}/`, body)
      } else {
        await api.post('/honeycomb/frame-sizes/', body)
      }
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={size ? `Edit frame ${size.name}` : 'Add frame size'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ALL_FIELDS)} />
        <div className="form-grid">
          <Field label="Name" errors={errors('name')} hint="As customers see it, e.g. Medium">
            <input value={values.name} onChange={set('name')} required />
          </Field>
          <Field label="Product" errors={errors('style')} hint="Each honeycomb product has its own frames and page">
            <select value={values.style} onChange={set('style')}>
              {STYLES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Shape" errors={errors('shape')}>
            <select value={values.shape} onChange={set('shape')}>
              {SHAPES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Picture width (mm)" errors={errors('art_width_mm')} hint="Portrait; landscape swaps them">
            <input inputMode="decimal" value={values.art_width_mm} onChange={set('art_width_mm')} required />
          </Field>
          <Field label="Picture height (mm)" errors={errors('art_height_mm')}>
            <input inputMode="decimal" value={values.art_height_mm} onChange={set('art_height_mm')} required />
          </Field>
          <Field label="Frame width (mm)" errors={errors('frame_width_mm')} hint="The solid border round the picture">
            <input inputMode="decimal" value={values.frame_width_mm} onChange={set('frame_width_mm')} />
          </Field>
          <Field label="Portrait" errors={errors('allow_portrait')} hint="Offered upright">
            <input type="checkbox" checked={values.allow_portrait} onChange={flag('allow_portrait')} />
          </Field>
          <Field label="Landscape" errors={errors('allow_landscape')} hint="Offered on its side">
            <input type="checkbox" checked={values.allow_landscape} onChange={flag('allow_landscape')} />
          </Field>
          <Field label="Add-on" errors={errors('addon_name')} hint="Optional, e.g. Hanging kit">
            <input value={values.addon_name} onChange={set('addon_name')} />
          </Field>
          <Field label="Sold as" errors={errors('product')} hint="Unit-tracked honeycomb products only">
            <select value={values.product} onChange={set('product')} required>
              <option value="">Choose…</option>
              {products
                .filter((p) => p.active || String(p.id) === values.product)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.sku} {p.name}
                    {p.active ? '' : ' (inactive)'}
                  </option>
                ))}
            </select>
          </Field>
          {profiles &&
            ([['process', 'process_profile', 'Process profile', 'Print profiles; empty uses the honeycomb default'],
              ['filament', 'filament_profile', 'Filament profile', 'Print profiles; empty uses the honeycomb default'],
              ['filament', 'white_filament_profile', 'White filament (two colours)',
                'The white part of black & white and line art; empty uses the honeycomb white default']] as const)
              .filter(([, name]) => name !== 'white_filament_profile' || values.style !== 'honeycomb')
              .map(([kind, name, label, hint]) => {
              return (
                <Field key={name} label={label} errors={errors(name)} hint={hint}>
                  <select value={values[name]} onChange={set(name)}>
                    <option value="">Honeycomb default</option>
                    {profiles
                      .filter((p) => p.kind === kind && (p.active || String(p.id) === values[name]))
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                          {p.active ? '' : ' (inactive)'}
                        </option>
                      ))}
                  </select>
                </Field>
              )
            })}
          {(['portrait', 'landscape'] as const).filter((o) => (round ? o === 'portrait'
            : o === 'portrait' ? values.allow_portrait : values.allow_landscape)).map((o) => {
            const name = `stand_${o}` as const
            return (
              <Field key={name} label={`Desk stand (${o})`} errors={errors(name)}
                hint="The stocked stand that fits this frame; Make the stand products below makes it">
                <select value={values[name]} onChange={set(name)}>
                  <option value="">None</option>
                  {accessories.filter((p) => p.active || String(p.id) === values[name]).map((p) => (
                    <option key={p.id} value={p.id}>{p.sku} {p.name}</option>
                  ))}
                </select>
              </Field>
            )
          })}
          <Field label="Order in the store" errors={errors('sort_order')} hint="Lower numbers come first">
            <input inputMode="numeric" value={values.sort_order} onChange={set('sort_order')} />
          </Field>
          <Field label="Active" errors={errors('active')} hint="Inactive sizes are not offered">
            <input type="checkbox" checked={values.active} onChange={flag('active')} />
          </Field>
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            {size ? 'Save frame' : 'Add frame size'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
      {size && <Stands size={size} canEdit={can(user, PERM.changeFrameSize)} onMade={(answer) => {
        // the pickers show the stands just made
        setValues((v) => ({ ...v, stand_portrait: answer.stand_portrait ? String(answer.stand_portrait) : '',
          stand_landscape: answer.stand_landscape ? String(answer.stand_landscape) : '' }))
        onBomChanged?.()
      }} />}
      {size && (
        <BomEditor
          base={`/honeycomb/frame-sizes/${size.id}/`}
          canEdit={can(user, PERM.changeFrameSize)}
          showCost={can(user, PERM.viewCosts)}
          onChanged={onBomChanged}
        />
      )}
      {size && (
        <FrameTestSlice
          size={size}
          dirty={(Object.keys(values) as (keyof Values)[]).some((k) => values[k] !== initial(size)[k])}
        />
      )}
    </Panel>
  )
}
