import type { BatchStatus } from '../../api/types'

/** One unit of an order as the batch column sees it, whatever its kind (#373). */
export interface OrderUnit {
  id: number
  unit_code: string
  product: number | undefined
  batch: { id: number; batch_no: string; status: BatchStatus } | null
  /** a batch may take it now: ready to print (or to reprint), of an active order, on no open plate */
  waiting: boolean
}

export const OPEN: BatchStatus[] = ['planned', 'in_progress']
const ACTIVE_ORDER = ['confirmed', 'in_production']

export function isWaiting(
  status: string,
  readyStatuses: string[],
  orderStatus: string,
  batchStatus?: BatchStatus | null,
) {
  return (
    readyStatuses.includes(status) && ACTIVE_ORDER.includes(orderStatus) && !(batchStatus && OPEN.includes(batchStatus))
  )
}

/** The plan screen with the product chosen and these units ticked. */
export function planLink(product: number, units: number[]) {
  return `/batches/new?product=${product}&units=${units.join(',')}`
}
