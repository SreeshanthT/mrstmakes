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
  viewProducts: 'catalog.view_product',
  addProduct: 'catalog.add_product',
  viewParts: 'catalog.view_productpart',
  addPart: 'catalog.add_productpart',
  changePart: 'catalog.change_productpart',
  viewPartStock: 'inventory.view_partstocklot',
  adjustPartStock: 'inventory.adjust_partstocklot',
  viewPrinters: 'catalog.view_printer',
  viewLithophane: 'fulfilment.view_lithophaneunit',
  addPrinter: 'catalog.add_printer',
  changePrinter: 'catalog.change_printer',
  viewSpools: 'catalog.view_filamentspool',
  addSpool: 'catalog.add_filamentspool',
  changeSpool: 'catalog.change_filamentspool',
  viewSettings: 'core.view_setting',
  changeSettings: 'core.change_setting',
  viewUsers: 'auth.view_user',
  addUser: 'auth.add_user',
  changeUser: 'auth.change_user',
} as const

export type Perm = (typeof PERM)[keyof typeof PERM]

export function can(user: { permissions?: readonly string[] } | null | undefined, perm: Perm): boolean {
  return !!user?.permissions?.includes(perm)
}

/** The panel is the production module for now. Every screen reads batches, products and printers. */
export function canUsePanel(user: { permissions?: readonly string[] } | null | undefined): boolean {
  return can(user, PERM.viewBatches) && can(user, PERM.viewProducts) && can(user, PERM.viewPrinters)
}
