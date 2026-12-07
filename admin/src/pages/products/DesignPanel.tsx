import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { DesignSlice, Product } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Table, type Column } from '../../ui/Table'

export const SLICE_POLL_MS = 3000
const ART_TYPES = ['image/jpeg', 'image/png', 'image/webp']

/** A size's own price: Save sets it, Clear goes back to the suggested price. */
function PriceCell({ row, productId, canChange, onSaved }: {
  row: DesignSlice
  productId: number
  canChange: boolean
  onSaved: (row: DesignSlice) => void
}) {
  const [value, setValue] = useState(row.price_override ?? '')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function save(price: string | null) {
    setBusy(true)
    setError(null)
    try {
      const next = await api.patch<DesignSlice>(`/products/${productId}/design-slices/`,
        { slice: row.id, price_override: price })
      setValue(next.price_override ?? '')
      onSaved(next)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  if (!canChange) return <>{formatMoney(row.price)}</>
  return (
    <div className="inline-form">
      <label className="visually-hidden" htmlFor={`price-${row.id}`}>Price for {row.size.name}</label>
      <input id={`price-${row.id}`} inputMode="decimal" size={8} value={value}
        placeholder={row.suggested_price ?? ''} onChange={(e) => setValue(e.target.value)}
        aria-invalid={error !== null ? true : undefined}
        aria-describedby={error !== null ? `price-${row.id}-error` : undefined} />
      <button type="button" className="link-button" disabled={busy || !value.trim()}
        onClick={() => void save(value.trim())}>
        Save<span className="visually-hidden"> price for {row.size.name}</span>
      </button>
      {row.price_override !== null && (
        <button type="button" className="link-button" disabled={busy} onClick={() => void save(null)}>
          Clear<span className="visually-hidden"> price for {row.size.name}</span>
        </button>
      )}
      {error !== null && (
        <p id={`price-${row.id}-error`} className="field-error" role="alert">
          {fieldErrors(error, 'price_override')[0] ?? formErrorMessage(error, ['price_override']) ?? 'The price was not saved.'}
        </p>
      )}
    </div>
  )
}

/**
 * The store side of a lithophane product (docs/06 "ready-made designs"): mark it a design, give it artwork, slice
 * it at every size, set the prices and put it on sale. Every rule is the API's; this shows its answers.
 */
export function DesignPanel({ product, canChange, onChanged }: {
  product: Product
  canChange: boolean
  onChanged: () => void
}) {
  const [error, setError] = useState<unknown>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [picker, setPicker] = useState(0)
  const stored = product.store_description ?? ''
  const [description, setDescription] = useState(stored)
  const [lastStored, setLastStored] = useState(stored)
  if (stored !== lastStored) {
    // saved here or changed elsewhere: the box shows what the server holds
    setLastStored(stored)
    setDescription(stored)
  }
  const user = useUser()
  const canMakeStock = canChange && can(user, PERM.addProduct)
  const canPlan = can(user, PERM.planBatch)
  const [slices, setSlices] = useState<DesignSlice[] | null>(null)
  const [sliceVersion, setSliceVersion] = useState(0)
  const isDesign = !!product.is_design

  // the slices, read again every few seconds while any is being sliced
  useEffect(() => {
    if (!isDesign) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | null = null
    const load = async () => {
      try {
        const rows = await api.get<DesignSlice[]>(`/products/${product.id}/design-slices/`, { signal: controller.signal })
        setSlices(rows)
        if (rows.some((r) => r.status === 'slicing')) timer = setTimeout(load, SLICE_POLL_MS)
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err)
        timer = setTimeout(load, SLICE_POLL_MS * 2) // a passing hiccup: keep following
      }
    }
    void load()
    return () => {
      controller.abort()
      if (timer) clearTimeout(timer)
    }
  }, [isDesign, product.id, sliceVersion])

  async function run(label: string, action: () => Promise<void>, done: string) {
    setBusy(label)
    setError(null)
    setMessage('')
    try {
      await action()
      setMessage(done)
      onChanged()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(null)
    }
  }

  const patch = (body: Partial<Product>) => api.patch<Product>(`/products/${product.id}/`, body).then(() => undefined)

  async function uploadArt() {
    if (!file) return
    const type = file.type
    const started = await api.post<Product & { upload_url: string }>(`/products/${product.id}/design-image/`,
      { content_type: type })
    try {
      await api.putFile(started.upload_url, file, type)
    } catch {
      throw new ApiError(0, 'upload_failed', 'The file did not upload; the current artwork is kept. Try again.')
    }
    await api.post(`/products/${product.id}/design-image/confirm/`)
    setFile(null)
    setPicker((n) => n + 1)
    setSliceVersion((n) => n + 1) // new artwork: the server slices the sized design again
  }

  const sliced = (slices ?? []).length > 0

  const columns: Column<DesignSlice>[] = [
    { key: 'size', header: 'Size', render: (r) => <>{r.size.name}{!r.size.active && <span className="muted"> (not on sale)</span>}</> },
    {
      key: 'status', header: 'Status',
      render: (r) => <>{r.status}{r.status === 'failed' && r.failure_reason && <span className="muted">: {r.failure_reason}</span>}</>,
    },
  ]
  if (slices?.some((r) => 'grams' in r)) {
    columns.push({ key: 'grams', header: 'Filament (g)', render: (r) => r.grams ?? '—' })
    columns.push({ key: 'minutes', header: 'Print (min)', render: (r) => r.minutes ?? '—' })
  }
  columns.push({ key: 'suggested', header: 'Suggested', render: (r) => formatMoney(r.suggested_price) })
  columns.push({
    key: 'price', header: 'Price',
    render: (r) => (
      <PriceCell key={`${r.id}-${r.price_override ?? ''}`} row={r} productId={product.id} canChange={canChange}
        onSaved={(next) => setSlices((rows) => rows?.map((x) => (x.id === next.id ? next : x)) ?? null)} />
    ),
  })
  columns.push({
    key: 'file', header: 'Print file',
    render: (r) => (r.sliced_3mf_url ? <a href={r.sliced_3mf_url}>.3mf<span className="visually-hidden"> for {r.size.name}</span></a> : '—'),
  })
  columns.push({
    // printed ahead (#362): sold from stock while there is some, else printed to order
    key: 'stock', header: 'In stock',
    render: (r) => (r.stock ? (
      <>
        <Link to={`/stock/${r.stock.product}`}>{r.stock.available}<span className="visually-hidden"> of {r.stock.sku} in stock</span></Link>
        {canPlan && <> · <Link to={`/batches/new?product=${r.stock.product}`}>Plan a batch<span className="visually-hidden"> of {r.size.name}</span></Link></>}
      </>
    ) : r.status === 'ready' && r.size.active && canMakeStock ? (
      <button type="button" className="link-button" disabled={busy !== null}
        onClick={() => void run('stock', async () => {
          setSlices(await api.post<DesignSlice[]>(`/products/${product.id}/design-slices/stock/`, { slice: r.id }))
        }, `A stock product for ${r.size.name} is made: plan a batch to print it ahead.`)}>
        Make stock product<span className="visually-hidden"> for {r.size.name}</span>
      </button>
    ) : <span className="muted">Printed to order</span>),
  })

  return (
    <section className="panel" aria-label="Store design">
      <h2>Store design</h2>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {message && <p className="notice" role="status">{message}</p>}
      <label className="checkbox">
        <input type="checkbox" checked={isDesign} disabled={!canChange || busy !== null}
          onChange={(e) => {
            const on = e.target.checked
            // the artwork is deleted for good when it stops being a design
            if (!on && product.design_image_url
              && !window.confirm('Stop selling this as a design? Its artwork is deleted and cannot be brought back.')) return
            void run('design', () => patch({ is_design: on }),
              on ? 'Marked as a ready-made design.' : 'No longer a design: its artwork was removed.')
          }} />
        Ready-made design (the shop's own artwork, sold at every lithophane size)
      </label>

      {isDesign && (
        <>
          <h3>Artwork</h3>
          {product.design_image_url ? (
            <img className="unit-image" src={product.design_image_url} alt={`${product.name} artwork`} />
          ) : (
            <p className="muted">No artwork yet.</p>
          )}
          {canChange && (
            <div className="form-grid">
              <Field label="New artwork" errors={file && !ART_TYPES.includes(file.type) ? ['Choose a JPEG, PNG or WebP image.'] : []}>
                <input key={picker} type="file" accept={ART_TYPES.join(',')} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </Field>
              <div className="form-actions">
                <Button busy={busy === 'art'} disabled={!file || !ART_TYPES.includes(file.type) || busy !== null}
                  onClick={() => void run('art', uploadArt, sliced
                    ? 'Artwork uploaded. The design is sliced again at every size.'
                    : 'Artwork uploaded. Now slice it at every size.')}>
                  Upload artwork
                </Button>
              </div>
            </div>
          )}

          <Field label="Store description" hint="The line the store shows under the design.">
            <textarea value={description} maxLength={1000} rows={3} disabled={!canChange}
              onChange={(e) => setDescription(e.target.value)} />
          </Field>
          {canChange && (
            <div className="form-actions">
              <Button busy={busy === 'description'} disabled={busy !== null || description.trim() === stored}
                onClick={() => void run('description', () => patch({ store_description: description.trim() }), 'Description saved.')}>
                Save description
              </Button>
            </div>
          )}

          <h3>Sizes and prices</h3>
          {canChange && (
            <Button busy={busy === 'slice'} disabled={busy !== null || !product.design_image_url}
              onClick={() => void run('slice', async () => {
                setSlices(await api.post<DesignSlice[]>(`/products/${product.id}/slice-design/`))
                setSliceVersion((n) => n + 1)
              }, 'Slicing at every size. This takes a minute or two per size.')}>
              Slice at every size
            </Button>
          )}
          {slices && slices.some((r) => r.status === 'slicing') && <p role="status">Slicing… the table updates by itself.</p>}
          <Table caption="Design sizes" columns={columns} rows={slices ?? []} rowKey={(r) => r.id}
            empty="Not sliced yet." />

          <label className="checkbox">
            <input type="checkbox" checked={!!product.store_published} disabled={!canChange || busy !== null}
              onChange={(e) => void run('publish', () => patch({ store_published: e.target.checked }),
                e.target.checked ? 'On sale in the store.' : 'Taken off the store.')} />
            On sale in the store
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={!!product.store_featured}
              disabled={!canChange || busy !== null || !product.store_published}
              onChange={(e) => void run('featured', () => patch({ store_featured: e.target.checked }),
                e.target.checked ? 'Shown on the store home page.' : 'Taken off the home page.')} />
            Show on the store home page (Trending)
          </label>
          {!product.store_published && <p className="muted">Put it on sale first to show it on the home page.</p>}
          <Field label="Position" hint="1 comes first, in the store and on the home page; 0 means no position (after the numbered ones).">
            <input key={product.store_sort ?? 0} type="number" min={0} inputMode="numeric"
              defaultValue={product.store_sort ?? 0} disabled={!canChange || busy !== null}
              onBlur={(e) => {
                const box = e.target
                const stored = product.store_sort ?? 0
                const next = Number(box.value)
                if (box.value.trim() === '' || !Number.isInteger(next) || next < 0) {
                  box.value = String(stored) // only whole numbers from 0: back to the saved position
                  return
                }
                if (next === stored) return
                void run('sort', () => patch({ store_sort: next }).catch((err: unknown) => {
                  box.value = String(stored)
                  throw err
                }), 'Position saved.')
              }} />
          </Field>
        </>
      )}
    </section>
  )
}
