import type { ReactNode } from 'react'
import { PERM, type Perm } from '../auth/permissions'

/** 16 px line icons for the menu, drawn in the text colour. */
export const ICONS: Record<string, ReactNode> = {
  dashboard: <><rect x="2" y="2" width="5" height="6" rx="1" /><rect x="9" y="2" width="5" height="3" rx="1" /><rect x="9" y="7" width="5" height="7" rx="1" /><rect x="2" y="10" width="5" height="4" rx="1" /></>,
  orders: <><path d="M3 3h10l-1 9H4z" /><path d="M6 6V4.5a2 2 0 0 1 4 0V6" /></>,
  batches: <><rect x="2" y="9" width="12" height="4" rx="1" /><path d="M5 9V6h6v3M8 6V3" /></>,
  products: <><path d="M8 2l5.5 3v6L8 14l-5.5-3V5z" /><path d="M2.5 5L8 8l5.5-3M8 8v6" /></>,
  profiles: <><path d="M3 4h10M3 8h10M3 12h10" /><circle cx="6" cy="4" r="1.3" /><circle cx="10" cy="8" r="1.3" /><circle cx="5" cy="12" r="1.3" /></>,
  components: <><rect x="3" y="5" width="10" height="6" rx="1" /><path d="M5 5V3M8 5V3M11 5V3M5 11v2M8 11v2M11 11v2" /></>,
  shipments: <><path d="M1.5 4.5h8v6h-8z" /><path d="M9.5 6.5h3l2 2.5v1.5h-5" /><circle cx="4" cy="12" r="1.3" /><circle cx="12" cy="12" r="1.3" /></>,
  audit: <><path d="M4 2h6l3 3v9H4z" /><path d="M10 2v3h3M6 8h5M6 10.5h5M6 13h3" /></>,
  stock: <><rect x="2" y="9" width="5" height="5" rx=".5" /><rect x="9" y="9" width="5" height="5" rx=".5" /><rect x="5.5" y="3" width="5" height="5" rx=".5" /></>,
  spools: <><circle cx="8" cy="8" r="5.5" /><circle cx="8" cy="8" r="2" /></>,
  printers: <><rect x="2" y="2" width="12" height="12" rx="1.5" /><path d="M2 5.5h12M6 9.5h4M8 5.5v4" /></>,
  units: <><rect x="3" y="2" width="10" height="12" rx="1" /><path d="M5 11l2-3 1.5 2 1-1.2L11 11" /></>,
  sizes: <><rect x="2" y="4" width="7" height="9" rx="1" /><rect x="10" y="2" width="4" height="5" rx="1" /></>,
  honeycomb: <><path d="M5.5 2h5L13 6.3l-2.5 4.3h-5L3 6.3z" /><path d="M8 10.6V14M3 6.3H1M13 6.3h2" /></>,
  waste: <><path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 9h5.6l.7-9" /></>,
  users: <><circle cx="6" cy="5.5" r="2.5" /><path d="M1.5 14c.5-2.5 2.3-4 4.5-4s4 1.5 4.5 4" /><path d="M11 3.2a2.4 2.4 0 0 1 0 4.6M12.5 10.3c1 .6 1.8 1.9 2 3.7" /></>,
  designs: <><rect x="2" y="2" width="12" height="12" rx="1.5" /><circle cx="6" cy="6" r="1.5" /><path d="M2.5 12l3.5-3.5 2.5 2.5 2-2 3 3" /></>,
  home: <><path d="M2 7.5 8 2.5l6 5" /><path d="M3.5 6.5V14h9V6.5" /><path d="M6.5 14v-4h3v4" /></>,
  settings: <><circle cx="8" cy="8" r="2.2" /><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4" /></>,
}

export interface Item {
  to: string
  /** shown in the menu, short inside its group */
  label: string
  /** the full name for screen readers, when the short label needs its group to make sense */
  name?: string
  icon: keyof typeof ICONS
  perm: Perm
  also?: Perm
  end?: boolean
  /** another permission that shows the item on its own (a page with one tab per permission) */
  or?: Perm
  /** the item needs the production screens as a whole (batches, products and printers) */
  production?: boolean
}

/** The menu, grouped by the tool each page belongs to. Each item needs a permission; a group with none to show is left out. */
export const GROUPS: { title: string; items: Item[] }[] = [
  { title: 'Overview', items: [{ to: '/', label: 'Dashboard', icon: 'dashboard', perm: PERM.viewBatches, end: true, production: true }] },
  {
    title: 'Sales',
    items: [
      { to: '/orders', label: 'Orders', icon: 'orders', perm: PERM.viewOrders },
      { to: '/shipments', label: 'Shipments', icon: 'shipments', perm: PERM.viewShipments },
      { to: '/customers', label: 'Customers', icon: 'users', perm: PERM.viewCustomers },
    ],
  },
  {
    title: 'Production',
    items: [
      { to: '/batches', label: 'Batches', icon: 'batches', perm: PERM.viewBatches, production: true },
      { to: '/products', label: 'Products', icon: 'products', perm: PERM.viewParts, also: PERM.viewProducts },
      { to: '/print-profiles', label: 'Print profiles', icon: 'profiles', perm: PERM.viewProfiles },
      { to: '/components', label: 'Components', icon: 'components', perm: PERM.viewComponents },
    ],
  },
  {
    title: 'Inventory',
    items: [
      { to: '/stock', label: 'Stock', icon: 'stock', perm: PERM.viewStock, or: PERM.viewPartStock },
      { to: '/spools', label: 'Spools', icon: 'spools', perm: PERM.viewSpools },
    ],
  },
  { title: 'Printers', items: [{ to: '/printers', label: 'Printers', icon: 'printers', perm: PERM.viewPrinters }] },
  {
    title: 'Lithophane',
    items: [
      { to: '/lithophane', label: 'Units', name: 'Lithophane', icon: 'units', perm: PERM.viewLithophane },
      { to: '/lithophane-sizes', label: 'Sizes', name: 'Lithophane sizes', icon: 'sizes', perm: PERM.viewSizes },
    ],
  },
  {
    title: 'Honeycomb portrait',
    items: [
      { to: '/honeycomb', label: 'Pieces', name: 'Honeycomb', icon: 'honeycomb', perm: PERM.viewHoneycomb },
      { to: '/frame-sizes', label: 'Frame sizes', icon: 'sizes', perm: PERM.viewFrameSizes },
    ],
  },
  {
    title: 'Store',
    items: [{ to: '/designs', label: 'Ready-made designs', icon: 'designs', perm: PERM.viewProducts, also: PERM.changeProduct,
      or: PERM.viewHoneycombDesigns },
      { to: '/store-home', label: 'Home page', name: 'Store home page', icon: 'home', perm: PERM.viewShowcase },
    ],
  },
  { title: 'Reports', items: [{ to: '/reports/waste', label: 'Waste', icon: 'waste', perm: PERM.viewCosts }] },
  {
    title: 'Admin',
    items: [
      { to: '/users', label: 'Users', icon: 'users', perm: PERM.viewUsers },
      { to: '/settings', label: 'Settings', icon: 'settings', perm: PERM.viewSettings },
      { to: '/audit', label: 'Audit log', icon: 'audit', perm: PERM.viewAudit },
    ],
  },
]

/** Where a path sits in the menu: its group and item (the longest matching item), e.g. /lithophane-sizes ->
 * Lithophane / Sizes; a page under an item (/batches/7) belongs to that item. */
export function placeOf(path: string): { group: string; item: Item } | undefined {
  let best: { group: string; item: Item } | undefined
  for (const g of GROUPS) {
    for (const item of g.items) {
      const hit = item.to === '/' ? path === '/' : path === item.to || path.startsWith(`${item.to}/`)
      if (hit && (!best || item.to.length > best.item.to.length)) best = { group: g.title, item }
    }
  }
  return best
}
