import { api } from '../../api/client'
import type { Batch, HoneycombUnit, LithophaneUnit, Product } from '../../api/types'
import { PERM, type Perm } from '../../auth/permissions'

/** The units of a made-to-order product go onto a plate one by one: lithophanes or honeycomb pieces. */
export type UnitKind = 'lithophane' | 'honeycomb'

/** One unit as the plate screens show it, whatever its kind. */
export interface PlateUnit {
  id: number
  unit_code: string
  order_no: string
  /** the lithophane size or the honeycomb frame */
  size: string
  /** a unit printed again after a failed QC */
  reprint: boolean
}

export const UNIT_FIELD: Record<UnitKind, 'lithophane_units' | 'honeycomb_units'> = {
  lithophane: 'lithophane_units',
  honeycomb: 'honeycomb_units',
}

export const UNIT_LABEL: Record<UnitKind, string> = { lithophane: 'Lithophane units', honeycomb: 'Honeycomb pieces' }

/** The permission that lists the units of this kind. */
export const UNIT_VIEW_PERM: Record<UnitKind, Perm> = {
  lithophane: PERM.viewLithophane,
  honeycomb: PERM.viewHoneycomb,
}

export function productUnitKind(product: Pick<Product, 'category'>): UnitKind {
  return product.category === 'honeycomb' ? 'honeycomb' : 'lithophane'
}

/** The kind of units on this batch, or null for a batch of stock products. */
export function batchUnitKind(batch: Batch): UnitKind | null {
  if ((batch.honeycomb_units ?? []).length > 0) return 'honeycomb'
  return batch.lithophane_units.length > 0 ? 'lithophane' : null
}

export function batchUnitCodes(batch: Batch): string[] {
  return [...batch.lithophane_units, ...(batch.honeycomb_units ?? [])]
}

/** Units of one kind from the list endpoint, e.g. { plannable_for: productId } or { batch: batchId }. */
export async function loadUnits(
  kind: UnitKind,
  query: Record<string, string | number>,
  signal?: AbortSignal,
): Promise<PlateUnit[]> {
  if (kind === 'honeycomb') {
    const rows = await api.getAll<HoneycombUnit>('/honeycomb/units/', { query, signal })
    return rows.map((u) => ({
      id: u.id,
      unit_code: u.unit_code,
      order_no: u.order.order_no,
      size: u.frame.name,
      reprint: u.batch?.status === 'closed', // failed the QC of an earlier plate
    }))
  }
  const rows = await api.getAll<LithophaneUnit>('/lithophane/', { query, signal })
  return rows.map((u) => ({
    id: u.id,
    unit_code: u.unit_code,
    order_no: u.order_no,
    size: u.size,
    reprint: u.status === 'rejected',
  }))
}
