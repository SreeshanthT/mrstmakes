import { Navigate, Route, Routes } from 'react-router'
import { AuthProvider } from './auth/AuthContext'
import RequireAuth from './auth/RequireAuth'
import AppShell from './layout/AppShell'
import ComingSoon from './pages/ComingSoon'
import LoginPage from './pages/LoginPage'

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
          <Route path="printers" element={<ComingSoon title="Printers" />} />
          <Route path="spools" element={<ComingSoon title="Spools" />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}
