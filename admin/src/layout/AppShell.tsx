import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router'
import logo from '../../../branding/mr-st-makes-logo-white.svg'
import { useAuth, useUser } from '../auth/AuthContext'
import { can, canUseProduction } from '../auth/permissions'
import { GROUPS, ICONS, type Item } from './menu'

export default function AppShell() {
  const user = useUser()
  const { logout } = useAuth()
  const location = useLocation()
  const [open, setOpen] = useState(false) // the menu as a drawer, on a phone

  // a page opened from the drawer closes it
  useEffect(() => setOpen(false), [location.pathname])
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const visible = (item: Item) =>
    can(user, item.perm) && (!item.also || can(user, item.also)) && (!item.production || canUseProduction(user))
  const groups = GROUPS.map((g) => ({ ...g, items: g.items.filter(visible) })).filter((g) => g.items.length > 0)

  return (
    <div className={`app${open ? ' nav-open' : ''}`}>
      <header className="app-topbar">
        <button type="button" className="nav-toggle" aria-expanded={open} aria-controls="app-sidebar"
          onClick={() => setOpen((o) => !o)}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4h12M2 8h12M2 12h12" /></svg>
          <span className="visually-hidden">Menu</span>
        </button>
        <img className="topbar-logo" src={logo} alt="Mr. ST Makes" />
      </header>
      <aside className="app-sidebar" id="app-sidebar">
        <div className="sidebar-brand">
          <img src={logo} alt="Mr. ST Makes" />
          <span className="app-name">Ops</span>
        </div>
        <nav className="app-nav" aria-label="Main">
          {groups.map((g) => (
            <div key={g.title} className="nav-group">
              <p className="nav-group-title" aria-hidden="true">{g.title}</p>
              {g.items.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} aria-label={item.name}>
                  <svg viewBox="0 0 16 16" aria-hidden="true">{ICONS[item.icon]}</svg>
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-user">
          <span className="user-avatar" aria-hidden="true">{user.username.slice(0, 1).toUpperCase()}</span>
          <span className="user-text">
            <span className="user-name">{user.username}</span>
            <span className="app-role">{user.role}</span>
          </span>
          <button type="button" className="link-button inverse" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </aside>
      {open && <button type="button" className="nav-scrim" aria-label="Close the menu" onClick={() => setOpen(false)} />}
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  )
}
