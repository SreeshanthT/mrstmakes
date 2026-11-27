import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import NoAccessPage from '../pages/NoAccessPage'
import { ErrorBanner } from '../ui/ErrorBanner'
import { Loading } from '../ui/Loading'
import { useAuth } from './AuthContext'
import { canUsePanel } from './permissions'

export default function RequireAuth({ children }: { children: ReactNode }) {
  const { state, retry } = useAuth()
  const location = useLocation()
  if (state.status === 'checking') return <Loading label="Checking your session" />
  if (state.status === 'unreachable') {
    return (
      <div className="login">
        <div className="login-card">
          <ErrorBanner message={state.message} onRetry={retry} />
        </div>
      </div>
    )
  }
  if (state.status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  if (!canUsePanel(state.user)) return <NoAccessPage />
  return <>{children}</>
}
