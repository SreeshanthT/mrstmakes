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
  changeProduct: 'catalog.change_product',
  /** the store price and the shop listing (#338), the Owner */
  priceProduct: 'catalog.price_product',
  viewParts: 'catalog.view_productpart',
  addPart: 'catalog.add_productpart',
  changePart: 'catalog.change_productpart',
  viewStock: 'inventory.view_stocklot',
  adjustStock: 'inventory.adjust_stocklot',
  viewPartStock: 'inventory.view_partstocklot',
  adjustPartStock: 'inventory.adjust_partstocklot',
  viewSizes: 'catalog.view_lithophanesize',
  addSize: 'catalog.add_lithophanesize',
  changeSize: 'catalog.change_lithophanesize',
  viewPrinters: 'catalog.view_printer',
  viewFrameSizes: 'honeycomb.view_framesize',
  addFrameSize: 'honeycomb.add_framesize',
  changeFrameSize: 'honeycomb.change_framesize',
  viewShowcase: 'store.view_storeshowcase',
  addShowcase: 'store.add_storeshowcase',
  changeShowcase: 'store.change_storeshowcase',
  viewHoneycombDesigns: 'honeycomb.view_honeycombdesign',
  addHoneycombDesign: 'honeycomb.add_honeycombdesign',
  changeHoneycombDesign: 'honeycomb.change_honeycombdesign',
  viewHoneycomb: 'honeycomb.view_honeycombunit',
  changeHoneycomb: 'honeycomb.change_honeycombunit',
  viewLithophane: 'fulfilment.view_lithophaneunit',
  uploadLithophane: 'fulfilment.upload_lithophane',
  approveLithophane: 'fulfilment.approve_lithophane',
  rejectLithophane: 'fulfilment.reject_lithophane',
  addPrinter: 'catalog.add_printer',
  changePrinter: 'catalog.change_printer',
  viewSpools: 'catalog.view_filamentspool',
  addSpool: 'catalog.add_filamentspool',
  changeSpool: 'catalog.change_filamentspool',
  viewComponents: 'catalog.view_component',
  addComponent: 'catalog.add_component',
  changeComponent: 'catalog.change_component',
  viewSettings: 'core.view_setting',
  viewAudit: 'core.view_auditlog',
  changeSettings: 'core.change_setting',
  viewOrders: 'sales.view_salesorder',
  addOrder: 'sales.add_salesorder',
  confirmOrder: 'sales.confirm_salesorder',
  cancelOrder: 'sales.cancel_salesorder',
  recordPayment: 'sales.record_payment_salesorder',
  shipOrder: 'sales.ship_salesorder',
  viewShipments: 'fulfilment.view_shipment',
  markReturn: 'fulfilment.mark_return_shipment',
  restock: 'fulfilment.restock_shipment',
  viewCustomers: 'sales.view_customer',
  addCustomer: 'sales.add_customer',
  changeCustomer: 'sales.change_customer',
  viewChannels: 'sales.view_channel',
  viewProfiles: 'production.view_slicerprofile',
  addProfile: 'production.add_slicerprofile',
  changeProfile: 'production.change_slicerprofile',
  viewUsers: 'auth.view_user',
  addUser: 'auth.add_user',
  changeUser: 'auth.change_user',
} as const

export type Perm = (typeof PERM)[keyof typeof PERM]

export function can(user: { permissions?: readonly string[] } | null | undefined, perm: Perm): boolean {
  return !!user?.permissions?.includes(perm)
}

/** The production screens read batches, products and printers together. */
export function canUseProduction(user: { permissions?: readonly string[] } | null | undefined): boolean {
  return can(user, PERM.viewBatches) && can(user, PERM.viewProducts) && can(user, PERM.viewPrinters)
}

/** The panel opens for the production roles and for the order roles (Support, Packing). */
export function canUsePanel(user: { permissions?: readonly string[] } | null | undefined): boolean {
  return canUseProduction(user) || can(user, PERM.viewOrders)
}
