import { Navigate, Route, Routes } from 'react-router'
import { AuthProvider } from './auth/AuthContext'
import { useUser } from './auth/AuthContext'
import { canUseProduction, PERM } from './auth/permissions'
import RequireAuth from './auth/RequireAuth'
import RequirePerm from './auth/RequirePerm'
import AppShell from './layout/AppShell'
import DashboardPage from './pages/dashboard/DashboardPage'
import LoginPage from './pages/LoginPage'
import BatchDetailPage from './pages/batches/BatchDetailPage'
import BatchesPage from './pages/batches/BatchesPage'
import PlanBatchPage from './pages/batches/PlanBatchPage'
import LithophanePage from './pages/lithophane/LithophanePage'
import LithophaneUnitPage from './pages/lithophane/LithophaneUnitPage'
import LithophaneSizesPage from './pages/lithophaneSizes/LithophaneSizesPage'
import FrameSizesPage from './pages/frameSizes/FrameSizesPage'
import HoneycombPage from './pages/honeycomb/HoneycombPage'
import HoneycombUnitPage from './pages/honeycomb/HoneycombUnitPage'
import PrintProfilesPage from './pages/printProfiles/PrintProfilesPage'
import NewOrderPage from './pages/orders/NewOrderPage'
import OrderPage from './pages/orders/OrderPage'
import OrdersPage from './pages/orders/OrdersPage'
import PrintersPage from './pages/printers/PrintersPage'
import DesignPage from './pages/designs/DesignPage'
import DesignsPage from './pages/designs/DesignsPage'
import HoneycombDesignPage from './pages/designs/HoneycombDesignPage'
import StoreHomePage from './pages/storeHome/StoreHomePage'
import ProductPage from './pages/products/ProductPage'
import ProductsPage from './pages/products/ProductsPage'
import WastePage from './pages/reports/WastePage'
import SettingsPage from './pages/settings/SettingsPage'
import SpoolsPage from './pages/spools/SpoolsPage'
import AuditPage from './pages/audit/AuditPage'
import CustomerPage from './pages/customers/CustomerPage'
import CustomersPage from './pages/customers/CustomersPage'
import ShipmentPage from './pages/shipments/ShipmentPage'
import ShipmentsPage from './pages/shipments/ShipmentsPage'
import ProductStockPage from './pages/stock/ProductStockPage'
import StockPage from './pages/stock/StockPage'
import ComponentsPage from './pages/components/ComponentsPage'
import UsersPage from './pages/users/UsersPage'

/** The production dashboard, or the orders for a role that works with orders only (Support, Packing). */
function Home() {
  return canUseProduction(useUser()) ? <DashboardPage /> : <Navigate to="/orders" replace />
}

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
          <Route index element={<Home />} />
          <Route
            path="batches"
            element={
              <RequirePerm perm={PERM.viewBatches} production>
                <BatchesPage />
              </RequirePerm>
            }
          />
          <Route
            path="batches/new"
            element={
              <RequirePerm perm={PERM.planBatch} production>
                <PlanBatchPage />
              </RequirePerm>
            }
          />
          <Route
            path="batches/:id"
            element={
              <RequirePerm perm={PERM.viewBatches} production>
                <BatchDetailPage />
              </RequirePerm>
            }
          />
          <Route
            path="lithophane"
            element={
              <RequirePerm perm={PERM.viewLithophane}>
                <LithophanePage />
              </RequirePerm>
            }
          />
          <Route
            path="lithophane/:id"
            element={
              <RequirePerm perm={PERM.viewLithophane}>
                <LithophaneUnitPage />
              </RequirePerm>
            }
          />
          <Route
            path="orders"
            element={
              <RequirePerm perm={PERM.viewOrders}>
                <OrdersPage />
              </RequirePerm>
            }
          />
          <Route
            path="orders/new"
            element={
              <RequirePerm perm={PERM.addOrder}>
                <RequirePerm perm={PERM.viewChannels}>
                  <RequirePerm perm={PERM.viewCustomers}>
                    <NewOrderPage />
                  </RequirePerm>
                </RequirePerm>
              </RequirePerm>
            }
          />
          <Route
            path="orders/:id"
            element={
              <RequirePerm perm={PERM.viewOrders}>
                <OrderPage />
              </RequirePerm>
            }
          />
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
            path="designs"
            element={
              <RequirePerm perm={PERM.viewProducts} or={PERM.viewHoneycombDesigns}>
                <DesignsPage />
              </RequirePerm>
            }
          />
          <Route
            path="designs/lithophane/:id"
            element={
              <RequirePerm perm={PERM.viewProducts}>
                <DesignPage />
              </RequirePerm>
            }
          />
          <Route
            path="designs/honeycomb/:id"
            element={
              <RequirePerm perm={PERM.viewHoneycombDesigns}>
                <HoneycombDesignPage />
              </RequirePerm>
            }
          />
          <Route
            path="store-home"
            element={
              <RequirePerm perm={PERM.viewShowcase}>
                <StoreHomePage />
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
            path="honeycomb"
            element={
              <RequirePerm perm={PERM.viewHoneycomb}>
                <HoneycombPage />
              </RequirePerm>
            }
          />
          <Route
            path="honeycomb/:id"
            element={
              <RequirePerm perm={PERM.viewHoneycomb}>
                <HoneycombUnitPage />
              </RequirePerm>
            }
          />
          <Route
            path="frame-sizes"
            element={
              <RequirePerm perm={PERM.viewFrameSizes}>
                <FrameSizesPage />
              </RequirePerm>
            }
          />
          <Route
            path="lithophane-sizes"
            element={
              <RequirePerm perm={PERM.viewSizes}>
                <LithophaneSizesPage />
              </RequirePerm>
            }
          />
          <Route
            path="print-profiles"
            element={
              <RequirePerm perm={PERM.viewProfiles}>
                <PrintProfilesPage />
              </RequirePerm>
            }
          />
          <Route
            path="components"
            element={
              <RequirePerm perm={PERM.viewComponents}>
                <ComponentsPage />
              </RequirePerm>
            }
          />
          <Route
            path="audit"
            element={
              <RequirePerm perm={PERM.viewAudit}>
                <AuditPage />
              </RequirePerm>
            }
          />
          <Route
            path="customers"
            element={
              <RequirePerm perm={PERM.viewCustomers}>
                <CustomersPage />
              </RequirePerm>
            }
          />
          <Route
            path="customers/:id"
            element={
              <RequirePerm perm={PERM.viewCustomers}>
                <CustomerPage />
              </RequirePerm>
            }
          />
          <Route
            path="shipments"
            element={
              <RequirePerm perm={PERM.viewShipments}>
                <ShipmentsPage />
              </RequirePerm>
            }
          />
          <Route
            path="shipments/:id"
            element={
              <RequirePerm perm={PERM.viewShipments}>
                <ShipmentPage />
              </RequirePerm>
            }
          />
          <Route
            path="stock"
            element={
              <RequirePerm perm={PERM.viewStock} or={PERM.viewPartStock}>
                <StockPage />
              </RequirePerm>
            }
          />
          <Route
            path="stock/:productId"
            element={
              <RequirePerm perm={PERM.viewStock}>
                <ProductStockPage />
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
