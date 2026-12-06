import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Bom, BomLine, Component } from '../../api/types'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { UNITS } from '../components/units'

const UNIT_SHORT: Record<BomLine['unit'], string> = { pc: 'pcs', m: 'm', g: 'g' }

interface Loaded {
  bom: Bom
  /** active components to add; null when they cannot be read (no catalog.view_component) */
  components: Component[] | null
}

/**
 * "What goes with it": a lithophane size's or honeycomb frame's bill of materials (#318). Each line is a bought
 * component × quantity; the total goes into every piece's price. `base` is the size's API path, e.g.
 * `/lithophane-sizes/3/`.
 */
export default function BomEditor({ base, canEdit, showCost, onChanged }: {
  base: string
  canEdit: boolean
  showCost: boolean
  /** after every saved change, e.g. to refresh a list showing the parts cost */
  onChanged?: () => void
}) {
  const { data, error, loading, reload } = useApiData(async (signal): Promise<Loaded> => {
    const [bom, components] = await Promise.all([
      api.get<Bom>(`${base}bom/`, { signal }),
      canEdit
        ? api.getAll<Component>('/components/?active=true', { signal }).catch((err: unknown) => {
            if (err instanceof DOMException && err.name === 'AbortError') throw err
            return null
          })
        : Promise.resolve(null),
    ])
    return { bom, components }
  }, [base, canEdit])
  const [bom, setBom] = useState<Bom | null>(null)
  const [adding, setAdding] = useState({ component: '', qty: '1' })
  const [qtys, setQtys] = useState<Record<number, string>>({})
  const [actionError, setActionError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const shown = bom ?? data?.bom ?? null
  const onList = new Set(shown?.lines.map((l) => l.component) ?? [])
  const choices = (data?.components ?? []).filter((c) => !onList.has(c.id))

  async function act(call: () => Promise<Bom>) {
    setBusy(true)
    setActionError(null)
    try {
      setBom(await call())
      onChanged?.()
      return true
    } catch (err) {
      setActionError(err)
      return false
    } finally {
      setBusy(false)
    }
  }

  async function add(event: FormEvent) {
    event.preventDefault()
    if (await act(() => api.post<Bom>(`${base}bom/`, { component: Number(adding.component), qty: adding.qty.trim() }))) {
      setAdding({ component: '', qty: '1' })
    }
  }

  async function saveQty(line: BomLine) {
    const qty = (qtys[line.id] ?? line.qty).trim()
    if (await act(() => api.patch<Bom>(`${base}bom/${line.id}/`, { qty }))) {
      setQtys((q) => {
        const next = { ...q }
        delete next[line.id]
        return next
      })
    }
  }

  return (
    <section aria-label="What goes with it" className="test-slice">
      <h3>What goes with it</h3>
      <p className="muted">
        Bought parts every piece needs, such as the LED strip, USB port and switch, and what they cost per piece.
      </p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      <ErrorBanner message={formErrorMessage(actionError, ['component', 'qty'])} />
      {loading && !shown ? (
        <Loading label="Loading the bill of materials" />
      ) : shown && (
        <>
          {shown.lines.length === 0 ? (
            <p className="muted">Nothing yet.</p>
          ) : (
            <table className="bom-table">
              <caption className="visually-hidden">Bill of materials</caption>
              <thead>
                <tr>
                  <th scope="col">Component</th>
                  <th scope="col">Quantity</th>
                  {showCost && <th scope="col" className="num">Cost</th>}
                  {canEdit && <th scope="col"><span className="visually-hidden">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {shown.lines.map((line) => {
                  const typed = qtys[line.id]
                  return (
                    <tr key={line.id}>
                      <td>
                        {line.component_name}
                        {!line.component_active && <span className="badge">Inactive</span>}
                      </td>
                      <td>
                        {canEdit ? (
                          <span className="bom-qty">
                            <input aria-label={`Quantity of ${line.component_name}`} inputMode="decimal" size={6}
                              value={typed ?? line.qty} onChange={(e) => setQtys((q) => ({ ...q, [line.id]: e.target.value }))} />
                            {UNIT_SHORT[line.unit]}
                            {typed !== undefined && typed.trim() !== line.qty && (
                              <Button variant="secondary" busy={busy} onClick={() => void saveQty(line)}>
                                Save<span className="visually-hidden"> quantity of {line.component_name}</span>
                              </Button>
                            )}
                          </span>
                        ) : (
                          `${line.qty} ${UNIT_SHORT[line.unit]}`
                        )}
                      </td>
                      {showCost && <td className="num">{formatMoney(line.line_cost)}</td>}
                      {canEdit && (
                        <td>
                          <button type="button" className="link-button" disabled={busy}
                            onClick={() => void act(() => api.delete<Bom>(`${base}bom/${line.id}/`))}>
                            Remove<span className="visually-hidden"> {line.component_name}</span>
                          </button>
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
              {showCost && (
                <tfoot>
                  <tr>
                    <th scope="row">Components cost</th>
                    <td />
                    <td className="num">{formatMoney(shown.components_cost)}</td>
                    {canEdit && <td />}
                  </tr>
                </tfoot>
              )}
            </table>
          )}
          {canEdit && data?.components && (
            choices.length === 0 ? (
              <p className="muted">Every active component is on the list. Add more on the Components page.</p>
            ) : (
              <form onSubmit={add} className="bom-add" noValidate>
                <Field label="Component" errors={fieldErrors(actionError, 'component')}>
                  <select value={adding.component} onChange={(e) => setAdding((a) => ({ ...a, component: e.target.value }))}>
                    <option value="">Choose…</option>
                    {choices.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                        {showCost && c.unit_cost ? ` (${formatMoney(c.unit_cost)} ${UNITS[c.unit]})` : ''}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Quantity" errors={fieldErrors(actionError, 'qty')}>
                  <input inputMode="decimal" value={adding.qty} onChange={(e) => setAdding((a) => ({ ...a, qty: e.target.value }))} />
                </Field>
                <Button type="submit" variant="secondary" busy={busy} disabled={!adding.component || !adding.qty.trim()}>
                  Add to the list
                </Button>
              </form>
            )
          )}
        </>
      )}
    </section>
  )
}
