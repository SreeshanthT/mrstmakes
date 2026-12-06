import { useState, type FormEvent } from 'react'
import { api, ApiError, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product, SlicerProfile } from '../../api/types'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'

const SLICED_TYPES = ['model/3mf', 'application/vnd.ms-package.3dmanufacturing-3dmodel+xml']
const STL_TYPES = ['model/stl', 'application/sla', 'application/vnd.ms-pki.stl']

/** Upload a file in two steps: ask for a link, PUT it there, confirm. Returns the product as it is now. */
async function uploadTo(base: string, file: File, accepted: string[], body: Record<string, unknown> = {}) {
  const type = accepted.includes(file.type) ? file.type : 'application/octet-stream'
  const started = await api.post<{ upload_url: string; id?: number }>(base, { content_type: type, ...body })
  try {
    await api.putFile(started.upload_url, file, type)
  } catch {
    throw new ApiError(0, 'upload_failed', 'The file did not upload; nothing changed. Try again.')
  }
  return started
}

/**
 * A stocked product's store details and print configuration (#335): its photos, description and specs, and how
 * it is printed (profiles, filament, units per plate, grams and minutes per unit from a sliced file, the STL).
 */
export default function ProductDetails({ product, canChange, showCost, canSeeProfiles, onChanged }: {
  product: Product
  canChange: boolean
  showCost: boolean
  canSeeProfiles: boolean
  onChanged: (p: Product) => void
}) {
  const base = `/products/${product.id}/`
  const profiles = useApiData(
    (signal) => (canChange && canSeeProfiles ? api.get<SlicerProfile[]>('/slicer-profiles/', { signal })
      : Promise.resolve([] as SlicerProfile[])),
    [canChange, canSeeProfiles],
  )
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [text, setText] = useState({
    store_description: product.store_description ?? '',
    specs: (product.specs ?? []).map((s) => ({ ...s })),
  })
  const [config, setConfig] = useState({
    process_profile: product.process_profile ? String(product.process_profile) : '',
    filament_profile: product.filament_profile ? String(product.filament_profile) : '',
    filament_material: product.filament_material ?? '',
    filament_colour: product.filament_colour ?? '',
    units_per_plate: String(product.units_per_plate ?? 1),
  })

  async function run(what: string, call: () => Promise<Product>) {
    setBusy(what)
    setError(null)
    try {
      onChanged(await call())
      return true
    } catch (err) {
      setError(err)
      return false
    } finally {
      setBusy(null)
    }
  }

  const addPhoto = (file: File) => run('photo', async () => {
    const started = await uploadTo(`${base}images/`, file, ['image/jpeg', 'image/png', 'image/webp'])
    return api.post<Product>(`${base}images/${started.id}/confirm/`)
  })
  const uploadFile = (kind: 'stl' | 'sliced', file: File) => run(kind, async () => {
    await uploadTo(`${base}${kind}/`, file, kind === 'stl' ? STL_TYPES : SLICED_TYPES)
    return api.post<Product>(`${base}${kind}/confirm/`)
  })
  const images = product.images ?? []

  function saveText(event: FormEvent) {
    event.preventDefault()
    void run('text', () => api.patch<Product>(base, {
      store_description: text.store_description.trim(),
      specs: text.specs.filter((s) => s.label.trim() || s.value.trim()),
    }))
  }

  function saveConfig(event: FormEvent) {
    event.preventDefault()
    const id = (v: string) => (v ? Number(v) : null)
    const next: Record<string, unknown> = {
      process_profile: id(config.process_profile), filament_profile: id(config.filament_profile),
      filament_material: config.filament_material.trim(), filament_colour: config.filament_colour.trim(),
      units_per_plate: Number(config.units_per_plate),
    }
    const was: Record<string, unknown> = {
      process_profile: product.process_profile ?? null, filament_profile: product.filament_profile ?? null,
      filament_material: product.filament_material ?? '', filament_colour: product.filament_colour ?? '',
      units_per_plate: product.units_per_plate ?? 1,
    }
    // only what changed: an untouched profile made inactive since is not sent back
    const body = Object.fromEntries(Object.entries(next).filter(([k, v]) => v !== was[k]))
    if (Object.keys(body).length === 0) return
    void run('config', () => api.patch<Product>(base, body))
  }

  /** Move a photo one place earlier: the photos are numbered 1..n in their new order, sending only the changes. */
  function moveEarlier(i: number) {
    const order = images.map((img) => img.id)
    ;[order[i - 1], order[i]] = [order[i], order[i - 1]]
    void run('photo', async () => {
      let latest: Product = product
      for (const [n, imageId] of order.entries()) {
        if (images.find((img) => img.id === imageId)!.sort_order !== n + 1) {
          latest = await api.patch<Product>(`${base}images/${imageId}/`, { sort_order: n + 1 })
        }
      }
      return latest
    })
  }

  const fileInput = (label: string, accept: string, onFile: (f: File) => void) => (
    <label className="link-button bom-file">
      {label}
      <input type="file" accept={accept} className="visually-hidden" disabled={!!busy}
        onChange={(e) => {
          const file = e.target.files?.[0]
          e.target.value = ''
          if (file) onFile(file)
        }} />
    </label>
  )

  return (
    <>
      <ErrorBanner message={formErrorMessage(error, ['specs', 'store_description', 'process_profile',
        'filament_profile', 'filament_material', 'filament_colour', 'units_per_plate', 'images', 'content_type'])} />
      <section className="panel" aria-label="Photos">
        <h2>Photos</h2>
        {images.length === 0 ? <p className="muted">No photos yet.</p> : (
          <ul className="product-photos">
            {images.map((img, i) => (
              <li key={img.id}>
                <img src={img.url} alt={img.alt || `${product.name}, photo ${i + 1}`} />
                {canChange && (
                  <span className="row-actions">
                    <button type="button" className="link-button" disabled={!!busy || i === 0}
                      onClick={() => moveEarlier(i)}>
                      Earlier<span className="visually-hidden"> photo {i + 1}</span>
                    </button>
                    <button type="button" className="link-button" disabled={!!busy}
                      onClick={() => void run('photo', () => api.delete<Product>(`${base}images/${img.id}/`))}>
                      Remove<span className="visually-hidden"> photo {i + 1}</span>
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {canChange && fileInput(busy === 'photo' ? 'Uploading…' : 'Add a photo', 'image/jpeg,image/png,image/webp',
          (f) => void addPhoto(f))}
      </section>

      <form className="panel" aria-label="Description and specs" onSubmit={saveText} noValidate>
        <h2>Description and specs</h2>
        <Field label="Description" errors={fieldErrors(error, 'store_description')}>
          <textarea rows={3} maxLength={1000} value={text.store_description} disabled={!canChange}
            onChange={(e) => setText({ ...text, store_description: e.target.value })} />
        </Field>
        <table className="bom-table">
          <caption>Specs</caption>
          <tbody>
            {text.specs.map((s, i) => (
              <tr key={i}>
                <td><input aria-label={`Spec ${i + 1} label`} value={s.label} maxLength={80} disabled={!canChange}
                  onChange={(e) => setText({ ...text, specs: text.specs.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} /></td>
                <td><input aria-label={`Spec ${i + 1} value`} value={s.value} maxLength={80} disabled={!canChange}
                  onChange={(e) => setText({ ...text, specs: text.specs.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {canChange && (
          <div className="form-actions">
            <Button variant="secondary" disabled={text.specs.length >= 20}
              onClick={() => setText({ ...text, specs: [...text.specs, { label: '', value: '' }] })}>
              Add a spec
            </Button>
            <Button type="submit" busy={busy === 'text'}>Save description and specs</Button>
          </div>
        )}
      </form>

      <form className="panel" aria-label="Print configuration" onSubmit={saveConfig} noValidate>
        <h2>Print configuration</h2>
        <p className="muted">
          How it is printed, so every reprint starts from it. Upload the sliced Bambu file: its grams and minutes,
          divided by the units on a plate, become the figures per unit.
        </p>
        <dl className="print-facts">
          <dt>Per unit</dt>
          <dd>{Number(product.weight_g ?? 0)} g · {product.print_minutes ?? 0} min</dd>
          {showCost && (
            <>
              <dt>Estimated price</dt>
              <dd>{product.estimated_price ? formatMoney(product.estimated_price) : '—'}</dd>
            </>
          )}
          <dt>Sliced file</dt>
          <dd>{product.sliced_3mf_url ? <a href={product.sliced_3mf_url}>Download</a> : '—'}{' '}
            {canChange && fileInput(busy === 'sliced' ? 'Reading…' : 'Upload sliced .3mf', '.3mf',
              (f) => void uploadFile('sliced', f))}</dd>
          <dt>STL</dt>
          <dd>{product.stl_url ? <a href={product.stl_url}>Download</a> : '—'}{' '}
            {canChange && fileInput(busy === 'stl' ? 'Uploading…' : 'Upload STL', '.stl', (f) => void uploadFile('stl', f))}</dd>
        </dl>
        <div className="form-grid">
          {canChange && canSeeProfiles && (['process', 'filament'] as const).map((kind) => {
            const name = `${kind}_profile` as const
            return (
              <Field key={name} label={kind === 'process' ? 'Process profile' : 'Filament profile'} errors={fieldErrors(error, name)}>
                <select value={config[name]} onChange={(e) => setConfig({ ...config, [name]: e.target.value })}>
                  <option value="">None</option>
                  {(profiles.data ?? []).filter((p) => p.kind === kind && (p.active || String(p.id) === config[name]))
                    .map((p) => <option key={p.id} value={p.id}>{p.name}{p.active ? '' : ' (inactive)'}</option>)}
                </select>
              </Field>
            )
          })}
          <Field label="Filament material" errors={fieldErrors(error, 'filament_material')} hint="e.g. PLA Matte">
            <input value={config.filament_material} maxLength={40} disabled={!canChange}
              onChange={(e) => setConfig({ ...config, filament_material: e.target.value })} />
          </Field>
          <Field label="Filament colour" errors={fieldErrors(error, 'filament_colour')}>
            <input value={config.filament_colour} maxLength={40} disabled={!canChange}
              onChange={(e) => setConfig({ ...config, filament_colour: e.target.value })} />
          </Field>
          <Field label="Units per plate" errors={fieldErrors(error, 'units_per_plate')}
            hint="How many come off one plate of the sliced file">
            <input inputMode="numeric" value={config.units_per_plate} disabled={!canChange}
              onChange={(e) => setConfig({ ...config, units_per_plate: e.target.value })} />
          </Field>
        </div>
        {canChange && (
          <div className="form-actions">
            <Button type="submit" busy={busy === 'config'}>Save print configuration</Button>
          </div>
        )}
      </form>
    </>
  )
}
