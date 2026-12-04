import { NavLink, Outlet } from 'react-router'
import { useAuth, useUser } from '../auth/AuthContext'
import { can, canUseProduction, PERM, type Perm } from '../auth/permissions'

/** Each menu item needs a permission; the menu shows only what the signed-in user can open. */
/** `production`: the item needs the production screens as a whole (batches, products and printers). */
const MENU: { to: string; label: string; perm: Perm; also?: Perm; end?: boolean; production?: boolean }[] = [
  { to: '/', label: 'Dashboard', perm: PERM.viewBatches, end: true, production: true },
  { to: '/batches', label: 'Batches', perm: PERM.viewBatches, production: true },
  { to: '/orders', label: 'Orders', perm: PERM.viewOrders },
  { to: '/lithophane', label: 'Lithophane', perm: PERM.viewLithophane },
  { to: '/honeycomb', label: 'Honeycomb', perm: PERM.viewHoneycomb },
  { to: '/products', label: 'Products', perm: PERM.viewParts, also: PERM.viewProducts },
  { to: '/lithophane-sizes', label: 'Lithophane sizes', perm: PERM.viewSizes },
  { to: '/frame-sizes', label: 'Frame sizes', perm: PERM.viewFrameSizes },
  { to: '/printers', label: 'Printers', perm: PERM.viewPrinters },
  { to: '/print-profiles', label: 'Print profiles', perm: PERM.viewProfiles },
  { to: '/spools', label: 'Spools', perm: PERM.viewSpools },
  { to: '/reports/waste', label: 'Waste', perm: PERM.viewCosts },
  { to: '/users', label: 'Users', perm: PERM.viewUsers },
  { to: '/settings', label: 'Settings', perm: PERM.viewSettings },
]

export default function AppShell() {
  const user = useUser()
  const { logout } = useAuth()
  return (
    <div className="app">
      <header className="app-header">
        <span className="wordmark">Mr. ST Makes</span>
        <span className="app-name">Ops admin</span>
        <div className="app-user">
          <span>
            {user.username} <span className="app-role">{user.role}</span>
          </span>
          <button type="button" className="link-button inverse" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </header>
      <div className="app-body">
        <nav className="app-nav" aria-label="Main">
          {MENU.filter(
            (item) =>
              can(user, item.perm) && (!item.also || can(user, item.also)) && (!item.production || canUseProduction(user)),
          ).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <main className="app-main">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
