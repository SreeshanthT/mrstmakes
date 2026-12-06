import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import logo from '../../../branding/mr-st-makes-logo-white.svg'
import { useAuth, useUser } from '../auth/AuthContext'
import { can, canUseProduction } from '../auth/permissions'
import { GROUPS, ICONS, placeOf, type Item } from './menu'

const COLLAPSED_KEY = 'mstmakes.admin.navCollapsed'

/** Was the sidebar folded on this browser? Storage can be blocked: then it simply starts open. */
function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

function writeCollapsed(collapsed: boolean): void {
  try {
    window.localStorage.setItem(COLLAPSED_KEY, collapsed ? '1' : '0')
  } catch {
    // not remembered; the choice still holds for this visit
  }
}

export default function AppShell() {
  const user = useUser()
  const { logout } = useAuth()
  const location = useLocation()
  const [open, setOpen] = useState(false) // the menu as a drawer, on a phone
  const [collapsed, setCollapsed] = useState(readCollapsed) // the sidebar folded to icons, on a desktop
  const navRef = useRef<HTMLElement>(null)
  const drawerButton = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)

  // a page opened from the drawer closes it
  useEffect(() => setOpen(false), [location.pathname])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  // the drawer sits before the top bar in the page, so focus moves into it on open and back on close
  useEffect(() => {
    if (open) navRef.current?.querySelector<HTMLElement>('a')?.focus()
    else if (wasOpen.current) {
      const at = document.activeElement
      if (!at || at === document.body || navRef.current?.contains(at)) drawerButton.current?.focus()
    }
    wasOpen.current = open
  }, [open])

  function toggleCollapsed() {
    setCollapsed((c) => {
      writeCollapsed(!c)
      return !c
    })
  }

  const visible = (item: Item) =>
    ((can(user, item.perm) && (!item.also || can(user, item.also))) || (!!item.or && can(user, item.or)))
    && (!item.production || canUseProduction(user))
  const groups = GROUPS.map((g) => ({ ...g, items: g.items.filter(visible) })).filter((g) => g.items.length > 0)
  const place = placeOf(location.pathname)

  return (
    <div className={`app${open ? ' nav-open' : ''}${collapsed ? ' nav-collapsed' : ''}`}>
      <aside className="app-sidebar" id="app-sidebar">
        <div className="sidebar-brand">
          <img className="brand-full" src={logo} alt="Mr. ST Makes" />
          <span className="brand-mark" aria-hidden="true">ST</span>
          <span className="app-name">Ops</span>
        </div>
        <nav className="app-nav" aria-label="Main" ref={navRef}>
          {groups.map((g) => (
            <div key={g.title} className="nav-group">
              <p className="nav-group-title" aria-hidden="true">{g.title}</p>
              {g.items.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} aria-label={item.name}
                  title={collapsed ? (item.name ?? item.label) : undefined}>
                  <svg viewBox="0 0 16 16" aria-hidden="true">{ICONS[item.icon]}</svg>
                  <span className="nav-label">{item.label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      {open && <button type="button" className="nav-scrim" aria-label="Close the menu" onClick={() => setOpen(false)} />}
      <div className="app-content">
        <header className="app-topbar">
          {/* on a phone the button opens the drawer; on a desktop it folds the sidebar */}
          <button type="button" className="nav-toggle nav-toggle-drawer" aria-expanded={open} ref={drawerButton}
            aria-controls="app-sidebar" onClick={() => setOpen((o) => !o)}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4h12M2 8h12M2 12h12" /></svg>
            <span className="visually-hidden">Menu</span>
          </button>
          <button type="button" className="nav-toggle nav-toggle-collapse" aria-pressed={collapsed}
            aria-controls="app-sidebar" onClick={toggleCollapsed}
            title="Fold the menu">
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <rect x="1.5" y="2.5" width="13" height="11" rx="2" />
              <path d={collapsed ? 'M6 2.5v11M8.5 6.5 10 8l-1.5 1.5' : 'M6 2.5v11M10 6.5 8.5 8 10 9.5'} />
            </svg>
            <span className="visually-hidden">Fold the menu</span>
          </button>
          <img className="topbar-logo" src={logo} alt="Mr. ST Makes" />
          {place && (
            <nav className="crumbs" aria-label="You are here">
              <span>{place.group}</span>
              <span aria-hidden="true" className="crumb-sep">/</span>
              <span aria-current="page">{place.item.name ?? place.item.label}</span>
            </nav>
          )}
          <div className="topbar-user">
            <span className="user-avatar" aria-hidden="true">{user.username.slice(0, 1).toUpperCase()}</span>
            <span className="user-text">
              <span className="user-name">{user.username}</span>
              <span className="app-role">{user.role}</span>
            </span>
            <button type="button" className="btn btn-secondary btn-small" onClick={() => void logout()}>
              Sign out
            </button>
          </div>
        </header>
        <main className="app-main">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
