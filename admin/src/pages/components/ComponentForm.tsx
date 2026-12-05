import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Component } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'
import { UNITS } from './units'

const FIELDS = ['name', 'unit', 'unit_cost', 'notes'] as const
type Name = (typeof FIELDS)[number]
type Values = Record<Name, string> & { active: boolean }


function initial(c?: Component): Values {
  return { name: c?.name ?? '', unit: c?.unit ?? 'pc', unit_cost: c?.unit_cost ?? '', notes: c?.notes ?? '',
    active: c?.active ?? true }
}

/**
 * Add or edit a bought part (LED strip, USB port, switch…) and its cost per unit (#317). Bills of materials on
 * lithophane sizes and honeycomb frames pick these, so a new cost reaches every price that uses it.
 */
export default function ComponentForm({ component, showCost, onSaved, onCancel }: {
  component?: Component
  /** core.view_costs: without it an edit leaves the cost alone (the API does not send it) */
  showCost: boolean
  onSaved: (c: Component) => void
  onCancel: () => void
}) {
  const [values, setValues] = useState<Values>(() => initial(component))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: Name) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setValues((v) => ({ ...v, [name]: e.target.value }))
  const errors = (name: Name) => fieldErrors(error, name)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const editsCost = !component || showCost
    const body: Record<string, unknown> = { ...values, name: values.name.trim(), notes: values.notes.trim(),
      unit_cost: values.unit_cost.trim() }
    if (!editsCost) delete body.unit_cost
    try {
      onSaved(component
        ? await api.patch<Component>(`/components/${component.id}/`, body)
        : await api.post<Component>('/components/', body))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={component ? `Edit ${component.name}` : 'Add component'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, [...FIELDS, 'active'])} />
        <div className="form-grid">
          <Field label="Name" errors={errors('name')} hint="For example LED strip, USB-C port, switch">
            <input value={values.name} onChange={set('name')} maxLength={120} required />
          </Field>
          <Field label="Unit" errors={errors('unit')}>
            <select value={values.unit} onChange={set('unit')}>
              <option value="pc">Piece</option>
              <option value="m">Metre</option>
              <option value="g">Gram</option>
            </select>
          </Field>
          {(!component || showCost) && (
            <Field label={`Cost ${UNITS[values.unit as Component['unit']]} (₹)`} errors={errors('unit_cost')}>
              <input inputMode="decimal" value={values.unit_cost} onChange={set('unit_cost')} required />
            </Field>
          )}
          <Field label="Notes" errors={errors('notes')} hint="Optional: where you buy it, its rating">
            <input value={values.notes} onChange={set('notes')} maxLength={500} />
          </Field>
          {component && (
            <Field label="Active" hint="An inactive component cannot be added to a bill of materials">
              <input type="checkbox" checked={values.active}
                onChange={(e) => setValues((v) => ({ ...v, active: e.target.checked }))} />
            </Field>
          )}
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!values.name.trim() || ((!component || showCost) && !values.unit_cost.trim())}>
            {component ? 'Save component' : 'Add component'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
