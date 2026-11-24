import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import NoAccessPage from '../pages/NoAccessPage'
import { Loading } from '../ui/Loading'
import { useAuth } from './AuthContext'
import { canUsePanel } from './roles'

export default function RequireAuth({ children }: { children: ReactNode }) {
  const { state } = useAuth()
  const location = useLocation()
  if (state.status === 'checking') return <Loading label="Checking your session" />
  if (state.status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  if (!canUsePanel(state.user.role)) return <NoAccessPage />
  return <>{children}</>
}
