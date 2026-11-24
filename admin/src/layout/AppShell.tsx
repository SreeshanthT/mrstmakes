import { NavLink, Outlet } from 'react-router'
import { useAuth, useUser } from '../auth/AuthContext'

const MENU = [
  { to: '/', label: 'Dashboard', end: true },
  { to: '/batches', label: 'Batches' },
  { to: '/printers', label: 'Printers' },
  { to: '/spools', label: 'Spools' },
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
          {MENU.map((item) => (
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
