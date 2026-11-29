import { Navigate, Route, Routes } from 'react-router'
import { AuthProvider } from './auth/AuthContext'
import { PERM } from './auth/permissions'
import RequireAuth from './auth/RequireAuth'
import RequirePerm from './auth/RequirePerm'
import AppShell from './layout/AppShell'
import DashboardPage from './pages/dashboard/DashboardPage'
import LoginPage from './pages/LoginPage'
import BatchDetailPage from './pages/batches/BatchDetailPage'
import BatchesPage from './pages/batches/BatchesPage'
import PlanBatchPage from './pages/batches/PlanBatchPage'
import PrintersPage from './pages/printers/PrintersPage'
import ProductPage from './pages/products/ProductPage'
import ProductsPage from './pages/products/ProductsPage'
import WastePage from './pages/reports/WastePage'
import SettingsPage from './pages/settings/SettingsPage'
import SpoolsPage from './pages/spools/SpoolsPage'
import UsersPage from './pages/users/UsersPage'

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
          <Route index element={<DashboardPage />} />
          <Route path="batches" element={<BatchesPage />} />
          <Route
            path="batches/new"
            element={
              <RequirePerm perm={PERM.planBatch}>
                <PlanBatchPage />
              </RequirePerm>
            }
          />
          <Route path="batches/:id" element={<BatchDetailPage />} />
          <Route
            path="products"
            element={
              <RequirePerm perm={PERM.viewParts}>
                <RequirePerm perm={PERM.viewProducts}>
                  <ProductsPage />
                </RequirePerm>
              </RequirePerm>
            }
          />
          <Route
            path="products/:id"
            element={
              <RequirePerm perm={PERM.viewParts}>
                <RequirePerm perm={PERM.viewProducts}>
                  <ProductPage />
                </RequirePerm>
              </RequirePerm>
            }
          />
          <Route
            path="printers"
            element={
              <RequirePerm perm={PERM.viewPrinters}>
                <PrintersPage />
              </RequirePerm>
            }
          />
          <Route
            path="spools"
            element={
              <RequirePerm perm={PERM.viewSpools}>
                <SpoolsPage />
              </RequirePerm>
            }
          />
          <Route
            path="reports/waste"
            element={
              <RequirePerm perm={PERM.viewCosts}>
                <WastePage />
              </RequirePerm>
            }
          />
          <Route
            path="users"
            element={
              <RequirePerm perm={PERM.viewUsers}>
                <UsersPage />
              </RequirePerm>
            }
          />
          <Route
            path="settings"
            element={
              <RequirePerm perm={PERM.viewSettings}>
                <SettingsPage />
              </RequirePerm>
            }
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}
