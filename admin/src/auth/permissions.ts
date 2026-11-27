/**
 * Screens and buttons follow the user's Django permissions (GET /me/ `permissions`), never the role
 * name, so a role changed in Django admin changes the panel too. The API checks the same permissions.
 */
export const PERM = {
  viewBatches: 'production.view_printbatch',
  planBatch: 'production.add_printbatch',
  runBatch: 'production.run_printbatch',
  qcBatch: 'production.qc_printbatch',
  viewCosts: 'core.view_costs',
  viewPrinters: 'catalog.view_printer',
  addPrinter: 'catalog.add_printer',
  changePrinter: 'catalog.change_printer',
  viewSpools: 'catalog.view_filamentspool',
  addSpool: 'catalog.add_filamentspool',
  changeSpool: 'catalog.change_filamentspool',
} as const

export type Perm = (typeof PERM)[keyof typeof PERM]

export function can(user: { permissions?: readonly string[] } | null | undefined, perm: Perm): boolean {
  return !!user?.permissions?.includes(perm)
}

/** The panel is the production module for now: it opens for anyone who can see batches. */
export function canUsePanel(user: { permissions?: readonly string[] } | null | undefined): boolean {
  return can(user, PERM.viewBatches)
}
