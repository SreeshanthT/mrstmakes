import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { LithophaneSize, Product, SlicerProfile } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { Panel } from '../../ui/Panel'
import BomEditor from '../bom/BomEditor'
import TestSlice from './TestSlice'

const TEXT_FIELDS = [
  'name', 'width_mm', 'height_mm', 'min_thickness_mm', 'max_thickness_mm', 'border_mm', 'addon_name',
  'product', 'sort_order', 'process_profile', 'filament_profile',
] as const
type Name = (typeof TEXT_FIELDS)[number]
type Values = Record<Name, string> & { active: boolean }
const ALL_FIELDS = [...TEXT_FIELDS, 'active']

function initial(s?: LithophaneSize): Values {
  return {
    name: s?.name ?? '',
    width_mm: s?.width_mm ?? '',
    height_mm: s?.height_mm ?? '',
    min_thickness_mm: s?.min_thickness_mm ?? '0.80',
    max_thickness_mm: s?.max_thickness_mm ?? '3.00',
    border_mm: s?.border_mm ?? '3.0',
    addon_name: s?.addon_name ?? '',
    product: s ? String(s.product) : '',
    sort_order: String(s?.sort_order ?? 0),
    process_profile: s?.process_profile ? String(s.process_profile) : '',
    filament_profile: s?.filament_profile ? String(s.filament_profile) : '',
    active: s?.active ?? true,
  }
}

/** The checks the panel can make before sending; the API checks everything again and has the last word. */
function localErrors(v: Values): Partial<Record<Name, string[]>> {
  const errors: Partial<Record<Name, string[]>> = {}
  const num = (s: string) => (s.trim() === '' ? NaN : Number(s))
  const [w, h, min, max, border] = [v.width_mm, v.height_mm, v.min_thickness_mm, v.max_thickness_mm, v.border_mm].map(num)
  if (!(w > 0 && w <= 256)) errors.width_mm = ['Between 0 and 256 mm.']
  if (!(h > 0 && h <= 256)) errors.height_mm = ['Between 0 and 256 mm.']
  if (!(min > 0)) errors.min_thickness_mm = ['More than 0.']
  if (!(max > min)) errors.max_thickness_mm = ['More than the minimum thickness.']
  if (w > 0 && h > 0 && border >= 0 && 2 * border >= Math.min(w, h)) {
    errors.border_mm = ['The border must leave room for the picture.']
  }
  if (!v.product) errors.product = ['Choose the lithophane product this size is sold as.']
  return errors
}

/**
 * Add or edit a lithophane size (Owner). The product is a unit-tracked lithophane product, so orders and print
 * plates group by size. A size is never deleted: untick Active to take it off the store. The picker offers
 * active products, plus the size's current product when that one was made inactive since.
 */
export default function SizeForm({
  size,
  products,
  profiles,
  onSaved,
  onCancel,
  onBomChanged,
}: {
  size?: LithophaneSize
  products: Product[]
  /** print profiles to choose from; undefined hides the pickers (no right to see profiles) */
  profiles?: SlicerProfile[]
  onSaved: () => void
  onCancel: () => void
  /** the bill of materials changed: the list's parts cost is stale */
  onBomChanged?: () => void
}) {
  const user = useUser()
  const [values, setValues] = useState<Values>(() => initial(size))
  const [local, setLocal] = useState<Partial<Record<Name, string[]>>>({})
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: Name) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setValues((v) => ({ ...v, [name]: e.target.value }))
  const errors = (name: Name) => local[name] ?? fieldErrors(error, name)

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
    // a new size sends a profile only when one is chosen: none means the lithophane default
    const keys = (Object.keys(tidy) as (keyof Values)[]).filter((k) =>
      size ? tidy[k] !== before[k] : !(k === 'process_profile' || k === 'filament_profile') || tidy[k] !== '',
    )
    const asId = (v: string) => (v === '' ? null : Number(v))
    const ids: (keyof Values)[] = ['product', 'process_profile', 'filament_profile']
    const body = Object.fromEntries(keys.map((k) => [k, ids.includes(k) ? asId(tidy[k] as string) : tidy[k]]))
    try {
      if (size) {
        if (keys.length) await api.patch(`/lithophane-sizes/${size.id}/`, body)
      } else {
        await api.post('/lithophane-sizes/', body)
      }
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={size ? `Edit size ${size.name}` : 'Add size'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ALL_FIELDS)} />
        <div className="form-grid">
          <Field label="Name" errors={errors('name')} hint="As customers see it, e.g. 15 x 20 cm">
            <input value={values.name} onChange={set('name')} required />
          </Field>
          <Field label="Width (mm)" errors={errors('width_mm')}>
            <input inputMode="decimal" value={values.width_mm} onChange={set('width_mm')} required />
          </Field>
          <Field label="Height (mm)" errors={errors('height_mm')} hint="Up to 256 mm, the printer's build volume">
            <input inputMode="decimal" value={values.height_mm} onChange={set('height_mm')} required />
          </Field>
          <Field label="Thinnest (mm)" errors={errors('min_thickness_mm')} hint="Where the photo is white">
            <input inputMode="decimal" value={values.min_thickness_mm} onChange={set('min_thickness_mm')} />
          </Field>
          <Field label="Thickest (mm)" errors={errors('max_thickness_mm')} hint="Where the photo is black">
            <input inputMode="decimal" value={values.max_thickness_mm} onChange={set('max_thickness_mm')} />
          </Field>
          <Field label="Border (mm)" errors={errors('border_mm')}>
            <input inputMode="decimal" value={values.border_mm} onChange={set('border_mm')} />
          </Field>
          <Field label="Add-on" errors={errors('addon_name')} hint="Optional, e.g. Wooden stand">
            <input value={values.addon_name} onChange={set('addon_name')} />
          </Field>
          <Field label="Product" errors={errors('product')} hint="Unit-tracked lithophane products only">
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
            (['process', 'filament'] as const).map((kind) => {
              const name = `${kind}_profile` as const
              return (
                <Field
                  key={name}
                  label={kind === 'process' ? 'Process profile' : 'Filament profile'}
                  errors={errors(name)}
                  hint="Print profiles; empty uses the lithophane default"
                >
                  <select value={values[name]} onChange={set(name)}>
                    <option value="">Lithophane default</option>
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
          <Field label="Order in the store" errors={errors('sort_order')} hint="Lower numbers come first">
            <input inputMode="numeric" value={values.sort_order} onChange={set('sort_order')} />
          </Field>
          <Field label="Active" errors={fieldErrors(error, 'active')} hint="Inactive sizes are not offered">
            <input
              type="checkbox"
              checked={values.active}
              onChange={(e) => setValues((v) => ({ ...v, active: e.target.checked }))}
            />
          </Field>
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            {size ? 'Save size' : 'Add size'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
      {size && (
        <BomEditor
          base={`/lithophane-sizes/${size.id}/`}
          canEdit={can(user, PERM.changeSize)}
          showCost={can(user, PERM.viewCosts)}
          onChanged={onBomChanged}
        />
      )}
      {size && (
        <TestSlice
          size={size}
          dirty={(Object.keys(values) as (keyof Values)[]).some((k) => values[k] !== initial(size)[k])}
        />
      )}
    </Panel>
  )
}
