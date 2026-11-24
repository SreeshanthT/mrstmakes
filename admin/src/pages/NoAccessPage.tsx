import { useAuth } from '../auth/AuthContext'
import { Button } from '../ui/Button'

/** Packing and Support (and users with no role) have no screens in this panel yet. */
export default function NoAccessPage() {
  const { state, logout } = useAuth()
  const user = state.status === 'signed-in' ? state.user : null
  return (
    <div className="login">
      <div className="login-card">
        <div className="login-brand">
          <span className="wordmark">Mr. ST Makes</span>
          <span className="app-name">Ops admin</span>
        </div>
        <h1>No access yet</h1>
        <p>
          {user?.role ? `The ${user.role} role` : 'Your account'} has no screens in this panel yet. The production
          screens are for the Owner and Production roles.
        </p>
        <Button variant="secondary" onClick={() => void logout()}>
          Sign out
        </Button>
      </div>
    </div>
  )
}
