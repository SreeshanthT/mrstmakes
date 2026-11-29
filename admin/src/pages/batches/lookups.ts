import { api } from '../../api/client'
import type { Printer, Product } from '../../api/types'

/** Printers and products by id, so batch rows can show codes and SKUs instead of ids. */
export interface Lookups {
  printers: Map<number, Printer>
  products: Map<number, Product>
}

export async function loadLookups(signal: AbortSignal): Promise<Lookups> {
  const [printers, products] = await Promise.all([
    api.getAll<Printer>('/printers/', { signal }),
    api.getAll<Product>('/products/', { signal }),
  ])
  return {
    printers: new Map(printers.map((p) => [p.id, p])),
    products: new Map(products.map((p) => [p.id, p])),
  }
}

export function printerCode(lookups: Lookups | null, id: number | null): string {
  if (id === null) return '—'
  return lookups?.printers.get(id)?.code ?? `#${id}`
}

export function productLabel(lookups: Lookups | null, id: number): string {
  const p = lookups?.products.get(id)
  return p ? `${p.sku} ${p.name}` : `#${id}`
}
