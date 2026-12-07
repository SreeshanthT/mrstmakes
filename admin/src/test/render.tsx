import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router'
import App from '../App'
import { writeToken } from '../auth/storage'

/** Render the whole app at a path, optionally signed in with a saved token. */
export function renderApp(path = '/', { token }: { token?: string } = {}) {
  writeToken(token ?? null)
  const user = userEvent.setup()
  const utils = render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
  return { user, ...utils }
}

/** Render one element inside a router (for components that use links). */
export function renderWithRouter(element: ReactElement, path = '/') {
  const user = userEvent.setup()
  return { user, ...render(<MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>) }
}

/** The panel's permissions as the API's default roles hand them out (backend apps/core/roles.py). */
export const PRODUCTION_PERMS = [
  'catalog.add_filamentspool', 'catalog.add_product', 'catalog.add_productpart', 'catalog.change_filamentspool',
  'catalog.change_product', 'catalog.change_productpart', 'catalog.view_filamentspool', 'catalog.view_lithophanesize',
  'catalog.view_component', 'catalog.view_printer',
  'catalog.view_product', 'honeycomb.add_framesize', 'honeycomb.change_framesize', 'honeycomb.view_framesize', 'honeycomb.change_honeycombunit', 'honeycomb.view_honeycombunit',
  'honeycomb.view_honeycombdesign', 'honeycomb.add_honeycombdesign', 'honeycomb.change_honeycombdesign',
  'catalog.view_productpart', 'fulfilment.reject_lithophane',
  'fulfilment.view_lithophaneunit', 'inventory.view_partstocklot', 'inventory.view_stocklot',
  'production.add_printbatch', 'production.add_slicerprofile', 'production.change_slicerprofile',
  'production.qc_printbatch', 'production.run_printbatch', 'production.view_printbatch',
  'production.view_slicerprofile',
]
/** Support (roles.py): orders, customers and lithophane approval, no production screens. */
const SUPPORT_PERMS = [
  'catalog.view_product', 'fulfilment.approve_lithophane', 'fulfilment.mark_return_shipment',
  'fulfilment.upload_lithophane', 'fulfilment.view_lithophaneunit', 'fulfilment.view_shipment',
  'inventory.view_stocklot', 'sales.add_customer', 'sales.add_salesorder', 'sales.cancel_salesorder',
  'sales.change_customer', 'sales.confirm_salesorder', 'sales.record_payment_salesorder', 'sales.view_channel',
  'sales.view_customer',
  'sales.view_salesorder',
]

const OWNER_PERMS = [
  ...PRODUCTION_PERMS, 'catalog.add_component', 'catalog.change_component', 'catalog.add_lithophanesize', 'catalog.add_printer', 'catalog.change_lithophanesize',
  'catalog.change_printer', 'catalog.price_product', 'core.change_setting', 'core.view_costs',
  'inventory.adjust_partstocklot', 'inventory.adjust_stocklot', 'sales.ship_salesorder', 'fulfilment.restock_shipment',
  'core.view_setting', 'core.view_auditlog', 'auth.view_user', 'auth.add_user', 'auth.change_user',
  'store.view_storeshowcase', 'store.add_storeshowcase', 'store.change_storeshowcase',
  ...SUPPORT_PERMS.filter((p) => !PRODUCTION_PERMS.includes(p)),
].sort()

export const OWNER = { id: 1, username: 'owner', role: 'Owner', is_superuser: true, permissions: OWNER_PERMS }
export const PRODUCTION = { id: 2, username: 'maker', role: 'Production Manager', permissions: PRODUCTION_PERMS }
/** Packing (roles.py): ship orders, returns and restock, read stock. */
export const PACKING = {
  id: 4, username: 'packer', role: 'Packing', permissions: [
    'catalog.view_product', 'sales.view_salesorder', 'sales.ship_salesorder', 'fulfilment.view_shipment',
    'fulfilment.mark_return_shipment', 'fulfilment.restock_shipment', 'inventory.view_stocklot',
    'honeycomb.view_framesize', 'honeycomb.view_honeycombunit',
  ],
}
export const SUPPORT = { id: 3, username: 'support', role: 'Support', permissions: SUPPORT_PERMS }
