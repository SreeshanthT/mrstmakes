import { Navigate, Route, Routes } from 'react-router'
import { AuthProvider } from './auth/AuthContext'
import RequireAuth from './auth/RequireAuth'
import AppShell from './layout/AppShell'
import ComingSoon from './pages/ComingSoon'
import LoginPage from './pages/LoginPage'
import PrintersPage from './pages/printers/PrintersPage'
import SpoolsPage from './pages/spools/SpoolsPage'

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          element={
            <RequireAuth>
              <AppShell />
            </RequireAuth>
          }
        >
          <Route index element={<ComingSoon title="Production" />} />
          <Route path="batches" element={<ComingSoon title="Batches" />} />
          <Route path="printers" element={<PrintersPage />} />
          <Route path="spools" element={<SpoolsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}
