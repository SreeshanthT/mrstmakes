import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, ApiError, fieldErrors, formErrorMessage } from '../../api/client'
import type { Bom, ComponentBomLine, Component, PrintedBomLine } from '../../api/types'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { UNITS } from '../components/units'

const UNIT_SHORT: Record<ComponentBomLine['unit'], string> = { pc: 'pcs', m: 'm', g: 'g' }
/** what the API takes for a sliced file; anything else (often an empty type) goes as plain bytes */
const PART_TYPES = ['model/3mf', 'application/vnd.ms-package.3dmanufacturing-3dmodel+xml']
const NEW_PART = { name: '', source: 'typed' as 'typed' | 'file', grams: '', minutes: '', cost: '' }

/** a printed part's row as typed, before it is saved */
interface PartEdit {
  name: string
  grams: string
  minutes: string
  cost: string
}

const asEdit = (line: PrintedBomLine): PartEdit => ({
  name: line.name,
  grams: line.grams ?? '',
  minutes: line.minutes === null ? '' : String(line.minutes),
  cost: line.filament_cost_per_kg ?? '',
})

interface Loaded {
  bom: Bom
  /** active components to add; null when they cannot be read (no catalog.view_component) */
  components: Component[] | null
}

/**
 * "What goes with it": a lithophane size's or honeycomb frame's bill of materials (#318, #319). A line is a bought
 * component × quantity, or a printed part (such as the photo frame) whose grams and minutes are typed in or read
 * from its sliced .3mf. The total goes into every piece's price. `base` is the size's API path, e.g.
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
  const [part, setPart] = useState(NEW_PART)
  const [partFile, setPartFile] = useState<File | null>(null)
  const [filePicker, setFilePicker] = useState(0)
  const [qtys, setQtys] = useState<Record<number, string>>({})
  const [edits, setEdits] = useState<Record<number, PartEdit>>({})
  const [actionError, setActionError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const shown = bom ?? data?.bom ?? null
  const onList = new Set(shown?.lines.flatMap((l) => (l.kind === 'component' ? [l.component] : [])) ?? [])
  const choices = (data?.components ?? []).filter((c) => !onList.has(c.id))
  const hasPrinted = shown?.lines.some((l) => l.kind === 'printed') ?? false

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

  /** a printed part's sliced file: a signed link, the PUT, then the API reads the grams and minutes */
  async function uploadFile(lineId: number, file: File): Promise<Bom> {
    const type = PART_TYPES.includes(file.type) ? file.type : 'application/octet-stream'
    const { upload_url } = await api.post<{ upload_url: string }>(`${base}bom/${lineId}/file/`, { content_type: type })
    try {
      await api.putFile(upload_url, file, type)
    } catch {
      throw new ApiError(0, 'upload_failed', 'The file did not upload; the numbers are kept. Try again.')
    }
    return api.post<Bom>(`${base}bom/${lineId}/file/confirm/`)
  }

  async function add(event: FormEvent) {
    event.preventDefault()
    if (await act(() => api.post<Bom>(`${base}bom/`, { component: Number(adding.component), qty: adding.qty.trim() }))) {
      setAdding({ component: '', qty: '1' })
    }
  }

  async function addPart(event: FormEvent) {
    event.preventDefault()
    const name = part.name.trim()
    const body: Record<string, unknown> = { kind: 'printed', name, source: part.source }
    if (part.source === 'typed') Object.assign(body, { grams: part.grams.trim(), minutes: part.minutes.trim() })
    if (part.cost.trim()) body.filament_cost_per_kg = part.cost.trim()
    const file = part.source === 'file' ? partFile : null
    const before = new Set(shown?.lines.map((l) => l.id) ?? [])
    const done = await act(async () => {
      const added = await api.post<Bom>(`${base}bom/`, body)
      if (!file) return added
      setBom(added) // the part is on the list even if its file is refused
      const line = added.lines.find((l) => l.kind === 'printed' && !before.has(l.id))
      if (!line) throw new ApiError(0, 'upload_failed', 'The part was added; upload its sliced file on its row.')
      return uploadFile(line.id, file)
    })
    if (done) {
      setPart(NEW_PART)
      setPartFile(null)
      setFilePicker((n) => n + 1)
    }
  }

  async function saveQty(line: ComponentBomLine) {
    const qty = (qtys[line.id] ?? line.qty).trim()
    if (await act(() => api.patch<Bom>(`${base}bom/${line.id}/`, { qty }))) {
      setQtys((q) => {
        const next = { ...q }
        delete next[line.id]
        return next
      })
    }
  }

  /** what changed on a printed part's row; typing grams or minutes sends both (it becomes a typed part) */
  function partChanges(line: PrintedBomLine): Record<string, unknown> {
    const typed = edits[line.id]
    if (!typed) return {}
    const was = asEdit(line)
    const body: Record<string, unknown> = {}
    if (typed.name.trim() !== was.name) body.name = typed.name.trim()
    if (typed.grams.trim() !== was.grams || typed.minutes.trim() !== was.minutes) {
      Object.assign(body, { grams: typed.grams.trim(), minutes: typed.minutes.trim() })
    }
    if (typed.cost.trim() !== was.cost) body.filament_cost_per_kg = typed.cost.trim() || null
    return body
  }

  async function savePart(line: PrintedBomLine) {
    const body = partChanges(line)
    if (await act(() => api.patch<Bom>(`${base}bom/${line.id}/`, body))) {
      setEdits((n) => {
        const next = { ...n }
        delete next[line.id]
        return next
      })
    }
  }

  const label = (line: ComponentBomLine | PrintedBomLine) => (line.kind === 'printed' ? line.name : line.component_name)

  function componentAmount(line: ComponentBomLine) {
    const typed = qtys[line.id]
    if (!canEdit) return `${line.qty} ${UNIT_SHORT[line.unit]}`
    return (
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
    )
  }

  function printedAmount(line: PrintedBomLine) {
    const from = line.source === 'file' ? (line.has_file ? 'from the sliced file' : 'waiting for the sliced file') : 'typed in'
    if (!canEdit) {
      return line.grams === null ? <span className="muted">{from}</span> : <>{line.grams} g · {line.minutes} min <span className="muted">({from})</span></>
    }
    const typed = edits[line.id] ?? asEdit(line)
    const changed = Object.keys(partChanges(line)).length > 0
    const edit = (key: keyof PartEdit) => (e: ChangeEvent<HTMLInputElement>) =>
      setEdits((n) => ({ ...n, [line.id]: { ...typed, [key]: e.target.value } }))
    return (
      <span className="bom-qty">
        <input aria-label={`Name of ${line.name}`} value={typed.name} onChange={edit('name')} />
        <input aria-label={`Grams of ${line.name}`} inputMode="decimal" value={typed.grams} onChange={edit('grams')} /> g
        <input aria-label={`Minutes of ${line.name}`} inputMode="numeric" value={typed.minutes} onChange={edit('minutes')} /> min
        {showCost && (
          <>
            <input aria-label={`Filament ₹ per kg of ${line.name}`} inputMode="decimal" placeholder="default"
              value={typed.cost} onChange={edit('cost')} /> ₹/kg
          </>
        )}
        {changed && (
          <Button variant="secondary" busy={busy} onClick={() => void savePart(line)}>
            Save<span className="visually-hidden"> changes to {line.name}</span>
          </Button>
        )}
        <span className="muted">{from}</span>
        <label className="link-button bom-file">
          {line.has_file ? 'Replace file' : 'Upload .3mf'}
          <span className="visually-hidden"> for {line.name}</span>
          <input type="file" accept=".3mf" className="visually-hidden" disabled={busy}
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) void act(() => uploadFile(line.id, file))
            }} />
        </label>
      </span>
    )
  }

  const footer = (title: string, value: string | null | undefined) => (
    <tr>
      <th scope="row">{title}</th>
      <td />
      <td className="num">{value == null ? '—' : formatMoney(value)}</td>
      {canEdit && <td />}
    </tr>
  )

  return (
    <section aria-label="What goes with it" className="test-slice">
      <h3>What goes with it</h3>
      <p className="muted">
        Bought parts every piece needs, such as the LED strip, USB port and switch, and the parts printed for it, such
        as the photo frame, with what they cost per piece.
      </p>
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      <ErrorBanner message={formErrorMessage(actionError, ['component', 'qty', 'name', 'source', 'grams', 'minutes', 'filament_cost_per_kg'])} />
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
                  <th scope="col">Part</th>
                  <th scope="col">Amount</th>
                  {showCost && <th scope="col" className="num">Cost</th>}
                  {canEdit && <th scope="col"><span className="visually-hidden">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {shown.lines.map((line) => (
                  <tr key={line.id}>
                    <td>
                      {label(line)}
                      {line.kind === 'component' && !line.component_active && <span className="badge">Inactive</span>}
                      {line.kind === 'printed' && <span className="badge">Printed</span>}
                    </td>
                    <td>{line.kind === 'component' ? componentAmount(line) : printedAmount(line)}</td>
                    {showCost && <td className="num">{line.line_cost == null ? '—' : formatMoney(line.line_cost)}</td>}
                    {canEdit && (
                      <td>
                        <button type="button" className="link-button" disabled={busy}
                          onClick={() => void act(() => api.delete<Bom>(`${base}bom/${line.id}/`))}>
                          Remove<span className="visually-hidden"> {label(line)}</span>
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
              {showCost && (
                <tfoot>
                  {footer('Components cost', shown.components_cost)}
                  {hasPrinted && footer('Printed parts cost', shown.printed_cost)}
                  {hasPrinted && footer('Total', shown.total_cost)}
                </tfoot>
              )}
            </table>
          )}
          {showCost && shown.cost_problem && (
            <p className="muted" role="note">The printed parts cannot be costed: {shown.cost_problem}</p>
          )}
          {canEdit && data?.components && (
            choices.length === 0 ? (
              <p className="muted">Every active component is on the list. Add more on the Components page.</p>
            ) : (
              <form onSubmit={add} className="bom-add" noValidate aria-label="Add a component">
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
          {canEdit && (
            <form onSubmit={addPart} className="bom-add" noValidate aria-label="Add a printed part">
              <Field label="Printed part" errors={fieldErrors(actionError, 'name')} hint="e.g. Front frame">
                <input value={part.name} onChange={(e) => setPart((p) => ({ ...p, name: e.target.value }))} />
              </Field>
              <fieldset className="bom-source">
                <legend>Grams and minutes</legend>
                {([['typed', 'Type the numbers'], ['file', 'Upload a sliced .3mf']] as const).map(([value, text]) => (
                  <label key={value}>
                    <input type="radio" name={`${base}-source`} value={value} checked={part.source === value}
                      onChange={() => setPart((p) => ({ ...p, source: value }))} />
                    {text}
                  </label>
                ))}
              </fieldset>
              {part.source === 'typed' ? (
                <>
                  <Field label="Grams" errors={fieldErrors(actionError, 'grams')}>
                    <input inputMode="decimal" value={part.grams} onChange={(e) => setPart((p) => ({ ...p, grams: e.target.value }))} />
                  </Field>
                  <Field label="Minutes" errors={fieldErrors(actionError, 'minutes')}>
                    <input inputMode="numeric" value={part.minutes} onChange={(e) => setPart((p) => ({ ...p, minutes: e.target.value }))} />
                  </Field>
                </>
              ) : (
                <Field label="Sliced file" hint="Exported from Bambu Studio or OrcaSlicer after slicing">
                  <input key={filePicker} type="file" accept=".3mf" onChange={(e) => setPartFile(e.target.files?.[0] ?? null)} />
                </Field>
              )}
              {showCost && (
                <Field label="Filament ₹ per kg" errors={fieldErrors(actionError, 'filament_cost_per_kg')}
                  hint="Empty uses the lithophane filament cost">
                  <input inputMode="decimal" value={part.cost} onChange={(e) => setPart((p) => ({ ...p, cost: e.target.value }))} />
                </Field>
              )}
              <Button type="submit" variant="secondary" busy={busy} disabled={
                !part.name.trim() || (part.source === 'typed' ? !part.grams.trim() || !part.minutes.trim() : !partFile)
              }>
                Add printed part
              </Button>
            </form>
          )}
        </>
      )}
    </section>
  )
}
