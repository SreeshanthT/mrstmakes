import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { HoneycombDesign, HoneycombDesignPrice } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import TunePanel from './tune/TunePanel'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'

const DESIGN_POLL_MS = 3000
const ART_TYPES = ['image/jpeg', 'image/png', 'image/webp']

/** The Owner's own price at one frame: Save sets it, Clear goes back to the sliced price. */
function OwnPrice({ row, designId, canChange, onSaved }: {
  row: HoneycombDesignPrice
  designId: number
  canChange: boolean
  onSaved: (rows: HoneycombDesignPrice[]) => void
}) {
  const [value, setValue] = useState(row.price_override ?? '')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function save(price: string | null) {
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.patch<HoneycombDesignPrice[]>(`/honeycomb/designs/${designId}/prices/`,
        { frame: row.frame.id, price_override: price }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  if (!canChange) return <>{row.price_override ? formatMoney(row.price_override) : '—'}</>
  return (
    <div className="inline-form">
      <input aria-label={`Own price in ${row.frame.name}`} inputMode="decimal" value={value}
        onChange={(e) => setValue(e.target.value)} />
      <Button variant="secondary" className="btn-small" busy={busy} disabled={!value.trim()}
        onClick={() => void save(value.trim())}>Save</Button>
      {row.price_override && (
        <Button variant="secondary" className="btn-small" disabled={busy} onClick={() => void save(null)}>Clear</Button>
      )}
      {error !== null && (
        <span className="field-error">{fieldErrors(error, 'price_override')[0] ?? formErrorMessage(error)}</span>
      )}
    </div>
  )
}

/** Name, description and orientation, saved together. A new orientation prices the design again; the picture's
 * own settings (product, tone, lines) are tuned in the Tune panel (#368). */
function DetailsForm({ design, hasOwnPrices, hasStock, onSaved }: {
  design: HoneycombDesign
  hasOwnPrices: boolean
  /** a new orientation unlinks its stock products (#361) */
  hasStock: boolean
  onSaved: (d: HoneycombDesign) => void
}) {
  const [values, setValues] = useState({ name: design.name, description: design.description, orient: design.orient })
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const orientChanged = values.orient !== design.orient
  const changed = values.name.trim() !== design.name || values.description.trim() !== design.description || orientChanged

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (orientChanged && (design.published || hasOwnPrices || hasStock)
      && !window.confirm('A new orientation prices the design again in every frame: it goes off sale until then, '
        + 'your own prices are cleared, and any stock products are unlinked (their stock stays). Go on?')) return
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.patch<HoneycombDesign>(`/honeycomb/designs/${design.id}/`,
        { name: values.name.trim(), description: values.description.trim(), orient: values.orient }))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel" aria-label="Details" onSubmit={(e) => void submit(e)} noValidate>
      <h2>Details</h2>
      <ErrorBanner message={formErrorMessage(error, ['name', 'description', 'orient'])} />
      <div className="form-grid">
        <Field label="Name" errors={fieldErrors(error, 'name')}>
          <input value={values.name} maxLength={120} onChange={(e) => setValues({ ...values, name: e.target.value })} />
        </Field>
        <Field label="Description" errors={fieldErrors(error, 'description')}>
          <textarea value={values.description} maxLength={1000} rows={2}
            onChange={(e) => setValues({ ...values, description: e.target.value })} />
        </Field>
        <Field label="Orientation" errors={fieldErrors(error, 'orient')}>
          <select value={values.orient}
            onChange={(e) => setValues({ ...values, orient: e.target.value as HoneycombDesign['orient'] })}>
            <option value="portrait">Portrait</option>
            <option value="landscape">Landscape</option>
          </select>
        </Field>
      </div>
      <div className="form-actions">
        <Button type="submit" busy={busy} disabled={!changed || !values.name.trim()}>Save details</Button>
      </div>
    </form>
  )
}

/**
 * One ready-made honeycomb design (docs/06 "/honeycomb/designs/"): artwork, the prepared cut-out, the price in
 * every frame, and the store switches. It reads itself again every few seconds while preparing or pricing.
 */
export default function HoneycombDesignPage() {
  const { id } = useParams()
  const user = useUser()
  const canChange = can(user, PERM.changeHoneycombDesign)
  const canMakeStock = canChange && can(user, PERM.addProduct)
  const canPlan = can(user, PERM.planBatch)
  const [design, setDesign] = useState<HoneycombDesign | null>(null)
  const [prices, setPrices] = useState<HoneycombDesignPrice[]>([])
  const [loadError, setLoadError] = useState<unknown>(null)
  const [error, setError] = useState<unknown>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [picker, setPicker] = useState(0)
  const [version, setVersion] = useState(0)

  // the design and its prices, read again while it is being prepared or priced
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | null = null
    const load = async () => {
      try {
        const [d, p] = await Promise.all([
          api.get<HoneycombDesign>(`/honeycomb/designs/${id}/`, { signal: controller.signal }),
          api.get<HoneycombDesignPrice[]>(`/honeycomb/designs/${id}/prices/`, { signal: controller.signal }),
        ])
        setDesign(d)
        setPrices(p)
        setLoadError(null)
        if (d.status === 'preparing' || p.some((r) => r.status === 'pricing')) timer = setTimeout(load, DESIGN_POLL_MS)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setLoadError(err)
        timer = setTimeout(load, DESIGN_POLL_MS * 2) // a passing hiccup: keep following
      }
    }
    void load()
    return () => {
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [id, version])

  const reload = () => setVersion((n) => n + 1)

  async function run(label: string, action: () => Promise<void>, done: string) {
    setBusy(label)
    setError(null)
    setMessage('')
    try {
      await action()
      setMessage(done)
      reload()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(null)
    }
  }

  if (!design) {
    return loadError ? <ErrorBanner message={formErrorMessage(loadError)} onRetry={reload} /> : <Loading />
  }

  const patch = (body: Partial<HoneycombDesign>) =>
    api.patch<HoneycombDesign>(`/honeycomb/designs/${design.id}/`, body).then(setDesign)

  async function uploadArt() {
    if (!file || !design) return
    const type = file.type
    const started = await api.post<HoneycombDesign & { upload_url: string }>(`/honeycomb/designs/${design.id}/art/`,
      { content_type: type })
    try {
      await api.putFile(started.upload_url, file, type)
    } catch {
      throw new ApiError(0, 'upload_failed', 'The file did not upload; the current artwork is kept. Try again.')
    }
    setDesign(await api.post<HoneycombDesign>(`/honeycomb/designs/${design.id}/art/confirm/`))
    setFile(null)
    setPicker((n) => n + 1)
  }

  const hasOwnPrices = prices.some((r) => r.price_override !== null)
  const working = design.status === 'preparing' || prices.some((r) => r.status === 'pricing')
  const columns: Column<HoneycombDesignPrice>[] = [
    {
      key: 'frame', header: 'Frame',
      render: (r) => <>{r.frame.name}{!r.frame.offered && <span className="muted"> (not offered now)</span>}</>,
    },
    {
      key: 'status', header: 'Status',
      render: (r) => <><StatusBadge status={r.status} />{r.failure_reason && <span className="muted"> {r.failure_reason}</span>}</>,
    },
    { key: 'sliced', header: 'Sliced price', align: 'right', render: (r) => formatMoney(r.suggested_price) },
    {
      key: 'own', header: 'Own price',
      render: (r) => (
        <OwnPrice key={`${r.frame.id}-${r.price_override ?? ''}`} row={r} designId={design.id} canChange={canChange}
          onSaved={(rows) => {
            setPrices(rows)
            reload() // an older read still on its way must not show the old price
          }} />
      ),
    },
    { key: 'price', header: 'Sells at', align: 'right', render: (r) => (r.price ? formatMoney(r.price) : '—') },
    {
      key: 'zip', header: 'Parts',
      render: (r) => (r.zip_url ? <a href={r.zip_url}>.zip<span className="visually-hidden"> for {r.frame.name}</span></a> : '—'),
    },
    {
      // printed ahead (#361): sold from stock while there is some, else printed to order
      key: 'stock', header: 'In stock',
      render: (r) => (
        <span className="stock-cell">
          {r.stock ? (
            <>
              <Link to={`/stock/${r.stock.product}`}>{r.stock.available}<span className="visually-hidden"> of {r.stock.sku} in stock</span></Link>
              {canPlan && <> · <Link to={`/batches/new?product=${r.stock.product}`}>Plan a batch<span className="visually-hidden"> of {r.frame.name}</span></Link></>}
            </>
          ) : r.status === 'priced' && r.frame.offered && canMakeStock ? (
            <button type="button" className="link-button" disabled={busy !== null}
              onClick={() => void run('stock', async () => {
                setPrices(await api.post<HoneycombDesignPrice[]>(`/honeycomb/designs/${design.id}/stock/`, { frame: r.frame.id }))
              }, `A stock product for ${r.frame.name} is made: plan a batch to print it ahead.`)}>
              Make stock product<span className="visually-hidden"> for {r.frame.name}</span>
            </button>
          ) : <span className="muted">Printed to order</span>}
          {r.stand && (
            <span className="muted"> · stand: <Link to={`/stock/${r.stand.product}`}>{r.stand.available}<span className="visually-hidden"> desk stands in stock</span></Link></span>
          )}
        </span>
      ),
    },
  ]

  return (
    <>
      <p><Link to="/designs?kind=honeycomb">← All designs</Link></p>
      <PageHeader title={design.name} eyebrow="Honeycomb design">
        <StatusBadge status={design.status} />
      </PageHeader>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {loadError !== null && (
        <p className="notice" role="status">Could not refresh this page just now; trying again… {formErrorMessage(loadError)}</p>
      )}
      {message && <p className="notice" role="status">{message}</p>}
      {design.status === 'failed' && design.failure_reason && (
        <p className="field-error">Could not finish: {design.failure_reason}</p>
      )}

      {canChange && (
        <DetailsForm key={`${design.id}|${design.name}|${design.description}|${design.orient}`}
          design={design}
          hasOwnPrices={hasOwnPrices} hasStock={prices.some((r) => r.stock !== null)} onSaved={(saved) => {
            setDesign(saved)
            reload() // a new orientation is priced again: follow it
          }} />
      )}

      {design.status === 'ready' && (
        <TunePanel key={`${design.id}|${design.prepared_url ? 'p' : ''}|${JSON.stringify(design.settings)}|${design.orient}`}
          design={design} canChange={canChange} hasOwnPrices={hasOwnPrices}
          hasStock={prices.some((r) => r.stock !== null)} onSaved={(saved) => {
            setDesign(saved)
            reload() // new settings are priced again: follow it
          }} />
      )}

      <section className="panel" aria-label="Artwork">
        <h2>Artwork</h2>
        <div className="unit-images">
          {design.art_url ? <img className="unit-image" src={design.art_url} alt={`${design.name} artwork`} />
            : <p className="muted">No artwork yet.</p>}
          {design.prepared_url && <img className="unit-image" src={design.prepared_url} alt={`${design.name}, prepared`} />}
        </div>
        {design.status === 'preparing' && <p role="status">Preparing the artwork… this page updates by itself.</p>}
        {canChange && (
          <div className="form-grid">
            <Field label="New artwork"
              hint="A new picture is prepared and priced again: the design leaves the store until then, and own prices are cleared."
              errors={file && !ART_TYPES.includes(file.type) ? ['Choose a JPEG, PNG or WebP image.'] : []}>
              <input key={picker} type="file" accept={ART_TYPES.join(',')} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </Field>
            <div className="form-actions">
              <Button busy={busy === 'art'} disabled={!file || !ART_TYPES.includes(file.type) || busy !== null}
                onClick={() => {
                  if (hasOwnPrices && !window.confirm('New artwork clears your own prices. Go on?')) return
                  void run('art', uploadArt, 'Artwork uploaded. It is prepared, then priced in every frame.')
                }}>
                Upload artwork
              </Button>
            </div>
          </div>
        )}
      </section>

      <section className="panel" aria-label="Frames and prices">
        <h2>Frames and prices</h2>
        {canChange && (
          <Button variant="secondary" busy={busy === 'reprice'} disabled={busy !== null || design.status !== 'ready' || working}
            onClick={() => void run('reprice', async () => {
              setPrices(await api.post<HoneycombDesignPrice[]>(`/honeycomb/designs/${design.id}/reprice/`))
            }, 'Pricing again in every frame. The design is off sale until the prices are in.')}>
            Re-price
          </Button>
        )}
        {prices.some((r) => r.status === 'pricing') && <p role="status">Pricing… the table updates by itself.</p>}
        <Table caption="Design prices" columns={columns} rows={prices} rowKey={(r) => r.frame.id}
          empty={design.status === 'ready' ? 'No frame offers this orientation.' : 'Priced once the artwork is prepared.'} />
      </section>

      <section className="panel" aria-label="In the store">
        <h2>In the store</h2>
        <label className="checkbox">
          <input type="checkbox" checked={design.published} disabled={!canChange || busy !== null || !design.active}
            onChange={(e) => void run('publish', () => patch({ published: e.target.checked }),
              e.target.checked ? 'On sale in the store.' : 'Taken off the store.')} />
          On sale in the store
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={design.featured}
            disabled={!canChange || busy !== null || !design.published || !design.active}
            onChange={(e) => void run('featured', () => patch({ featured: e.target.checked }),
              e.target.checked ? 'Shown on the store home page.' : 'Taken off the home page.')} />
          Show on the store home page (Trending)
        </label>
        {!design.active ? <p className="muted">Inactive: make it active to put it on sale.</p>
          : !design.published && <p className="muted">Put it on sale first to show it on the home page.</p>}
        <Field label="Position" hint="1 comes first, in the store and on the home page; 0 means no position (after the numbered ones).">
          <input key={design.sort} type="number" min={0} inputMode="numeric" defaultValue={design.sort}
            disabled={!canChange || busy !== null}
            onKeyDown={(e) => {
              if (e.key === 'Enter') e.currentTarget.blur() // saves, as leaving the box does
            }}
            onBlur={(e) => {
              const box = e.target
              const next = Number(box.value)
              if (box.value.trim() === '' || !Number.isInteger(next) || next < 0) {
                box.value = String(design.sort)
                return
              }
              if (next === design.sort) return
              void run('sort', () => patch({ sort: next }).catch((err: unknown) => {
                box.value = String(design.sort)
                throw err
              }), 'Position saved.')
            }} />
        </Field>
        <label className="checkbox">
          <input type="checkbox" checked={design.active} disabled={!canChange || busy !== null}
            onChange={(e) => void run('active', () => patch({ active: e.target.checked }),
              e.target.checked ? 'Active again.' : 'Made inactive: off the store.')} />
          Active
        </label>
      </section>
    </>
  )
}
