import { createBrowserRouter, type RouteObject } from 'react-router'
import { AppLayout } from '@/components/layout/AppLayout'
import { Root } from '@/components/layout/Root'
import { RedirectIfAuthenticated, RequireAuth, RequirePermission } from '@/features/auth/guards'
import { AdminIndexRedirect, AdminLayout } from '@/pages/admin/AdminLayout'
import { AuditLogPage } from '@/pages/admin/AuditLogPage'
import { MembersPage } from '@/pages/admin/MembersPage'
import { OrganizationSettingsPage } from '@/pages/admin/OrganizationSettingsPage'
import { RolesPage } from '@/pages/admin/RolesPage'
import { AcceptInvitePage } from '@/pages/auth/AcceptInvitePage'
import { ForgotPasswordPage } from '@/pages/auth/ForgotPasswordPage'
import { LoginPage } from '@/pages/auth/LoginPage'
import { RegisterPage } from '@/pages/auth/RegisterPage'
import { ResetPasswordPage } from '@/pages/auth/ResetPasswordPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import {
  ActivitiesPage,
  CustomerDetailPage,
  CustomersPage,
  LeadsPage,
  OpportunitiesPage,
} from '@/pages/crm/CrmPages'
import { AccountLedgerPage, AccountsPage } from '@/pages/finance/AccountsPages'
import { JournalEntryPage, JournalPage } from '@/pages/finance/JournalPages'
import {
  PeriodsPage,
  ReconciliationPage,
  SubledgersPage,
  TrialBalancePage,
} from '@/pages/finance/ReportPages'
import { PaymentMethodsPage, TaxRatesPage } from '@/pages/finance/SettingsPages'
import {
  BalanceSheetPage,
  PayablesAgingPage,
  ProfitAndLossPage,
  ReceivablesAgingPage,
} from '@/pages/finance/StatementPages'
import {
  EmployeeDetailPage,
  EmployeesPage,
  LeaveRequestsPage,
  LeaveTypesPage,
  MyHrPage,
  OrgStructurePage,
  PayrollRunDetailPage,
  PayrollRunsPage,
  SalaryComponentsPage,
} from '@/pages/hr/HrPages'
import {
  ApiKeysPage,
  EventsPage,
  InboundEventsPage,
  WebhookDeliveriesPage,
  WebhooksPage,
} from '@/pages/automation/AutomationPages'
import { AssistantPage } from '@/pages/assistant/AssistantPage'
import { PurchaseRequestsPage } from '@/pages/procurement/PurchaseRequestsPage'
import { ProductDetailPage } from '@/pages/inventory/ProductDetailPage'
import { ProductsPage } from '@/pages/inventory/ProductsPage'
import {
  CategoriesPage,
  MovementsPage,
  StockLevelsPage,
  ValuationPage,
  WarehousesPage,
} from '@/pages/inventory/StockPages'
import {
  AutomationIndex,
  ProjectsIndex,
  ProjectsLayout,
  AutomationLayout,
  CrmIndex,
  CrmLayout,
  FinanceIndex,
  FinanceLayout,
  HrIndex,
  HrLayout,
  InventoryIndex,
  InventoryLayout,
  ProcurementIndex,
  ProcurementLayout,
  SalesIndex,
  SalesLayout,
} from '@/pages/modules'
import {
  BillDetailPage,
  BillsPage,
  PurchaseOrderDetailPage,
  PurchaseOrderEditPage,
  PurchaseOrdersPage,
  SupplierPaymentsPage,
  SuppliersPage,
} from '@/pages/procurement/ProcurementPages'
import {
  CustomerPaymentsPage,
  DeliveriesPage,
  InvoiceDetailPage,
  InvoiceNewPage,
  InvoicesPage,
  SalesOrderDetailPage,
  SalesOrderEditPage,
  SalesOrdersPage,
} from '@/pages/sales/SalesPages'
import { ReportViewerPage, ReportsHomePage } from '@/pages/reports/ReportPages'
import {
  MyTasksPage,
  ProjectDetailPage,
  ProjectsPage,
  TimeEntriesPage,
} from '@/pages/projects/ProjectPages'
import {
  QuotationDetailPage,
  QuotationEditPage,
  QuotationsPage,
} from '@/pages/sales/QuotationPages'
import { ProfilePage } from '@/pages/ProfilePage'

/** Wrap child routes so they render only with the given permission. */
function guarded(code: string, children: RouteObject[]): RouteObject {
  return { element: <RequirePermission code={code} />, children }
}

export const routes: RouteObject[] = [
  {
    element: <Root />,
    children: [
      {
        element: <RedirectIfAuthenticated />,
        children: [
          { path: '/login', element: <LoginPage /> },
          { path: '/register', element: <RegisterPage /> },
          { path: '/forgot-password', element: <ForgotPasswordPage /> },
          { path: '/reset-password', element: <ResetPasswordPage /> },
        ],
      },
      { path: '/accept-invite', element: <AcceptInvitePage /> },
      {
        element: <RequireAuth />,
        children: [
          {
            path: '/',
            element: <AppLayout />,
            children: [
              { index: true, element: <DashboardPage /> },
              { path: 'profile', element: <ProfilePage /> },
              {
                path: 'admin',
                element: <AdminLayout />,
                children: [
                  { index: true, element: <AdminIndexRedirect /> },
                  {
                    element: <RequirePermission code="admin.view_organization" />,
                    children: [{ path: 'organization', element: <OrganizationSettingsPage /> }],
                  },
                  {
                    element: <RequirePermission code="admin.view_members" />,
                    children: [{ path: 'members', element: <MembersPage /> }],
                  },
                  {
                    element: <RequirePermission code="admin.manage_roles" />,
                    children: [{ path: 'roles', element: <RolesPage /> }],
                  },
                  {
                    element: <RequirePermission code="admin.view_audit_log" />,
                    children: [{ path: 'audit-log', element: <AuditLogPage /> }],
                  },
                ],
              },
              {
                path: 'inventory',
                element: <InventoryLayout />,
                children: [
                  { index: true, element: <InventoryIndex /> },
                  guarded('inventory.view_product', [
                    { path: 'products', element: <ProductsPage /> },
                    { path: 'products/:id', element: <ProductDetailPage /> },
                    { path: 'categories', element: <CategoriesPage /> },
                  ]),
                  guarded('inventory.view_stock', [
                    { path: 'stock', element: <StockLevelsPage /> },
                    { path: 'movements', element: <MovementsPage /> },
                    { path: 'warehouses', element: <WarehousesPage /> },
                  ]),
                  guarded('inventory.view_valuation', [
                    { path: 'valuation', element: <ValuationPage /> },
                  ]),
                ],
              },
              {
                path: 'finance',
                element: <FinanceLayout />,
                children: [
                  { index: true, element: <FinanceIndex /> },
                  guarded('finance.view_accounts', [
                    { path: 'accounts', element: <AccountsPage /> },
                    { path: 'tax-rates', element: <TaxRatesPage /> },
                    { path: 'payment-methods', element: <PaymentMethodsPage /> },
                  ]),
                  guarded('finance.view_journal', [
                    { path: 'journal', element: <JournalPage /> },
                    { path: 'journal/:id', element: <JournalEntryPage /> },
                    { path: 'periods', element: <PeriodsPage /> },
                  ]),
                  guarded('finance.view_reports', [
                    { path: 'accounts/:id', element: <AccountLedgerPage /> },
                    { path: 'trial-balance', element: <TrialBalancePage /> },
                    { path: 'inventory-reconciliation', element: <ReconciliationPage /> },
                    { path: 'subledgers', element: <SubledgersPage /> },
                    { path: 'profit-and-loss', element: <ProfitAndLossPage /> },
                    { path: 'balance-sheet', element: <BalanceSheetPage /> },
                  ]),
                  guarded('finance.view_receivables', [
                    { path: 'ar-aging', element: <ReceivablesAgingPage /> },
                  ]),
                  guarded('finance.view_payables', [
                    { path: 'ap-aging', element: <PayablesAgingPage /> },
                  ]),
                ],
              },
              {
                path: 'crm',
                element: <CrmLayout />,
                children: [
                  { index: true, element: <CrmIndex /> },
                  guarded('crm.view_customer', [
                    { path: 'customers', element: <CustomersPage /> },
                    { path: 'customers/:id', element: <CustomerDetailPage /> },
                  ]),
                  guarded('crm.view_lead', [{ path: 'leads', element: <LeadsPage /> }]),
                  guarded('crm.view_opportunity', [
                    { path: 'opportunities', element: <OpportunitiesPage /> },
                  ]),
                  guarded('crm.view_activity', [
                    { path: 'activities', element: <ActivitiesPage /> },
                  ]),
                ],
              },
              {
                path: 'sales',
                element: <SalesLayout />,
                children: [
                  { index: true, element: <SalesIndex /> },
                  guarded('sales.view_order', [
                    { path: 'quotations', element: <QuotationsPage /> },
                    { path: 'quotations/:id', element: <QuotationDetailPage /> },
                    { path: 'orders', element: <SalesOrdersPage /> },
                    { path: 'orders/:id', element: <SalesOrderDetailPage /> },
                  ]),
                  guarded('sales.create_order', [
                    { path: 'quotations/new', element: <QuotationEditPage /> },
                    { path: 'quotations/:id/edit', element: <QuotationEditPage /> },
                    { path: 'orders/new', element: <SalesOrderEditPage /> },
                    { path: 'orders/:id/edit', element: <SalesOrderEditPage /> },
                  ]),
                  guarded('sales.view_invoice', [
                    { path: 'invoices', element: <InvoicesPage /> },
                    { path: 'invoices/:id', element: <InvoiceDetailPage /> },
                  ]),
                  guarded('sales.manage_invoice', [
                    { path: 'invoices/new', element: <InvoiceNewPage /> },
                  ]),
                  guarded('sales.view_payment', [
                    { path: 'payments', element: <CustomerPaymentsPage /> },
                  ]),
                  guarded('sales.view_delivery', [
                    { path: 'deliveries', element: <DeliveriesPage /> },
                  ]),
                ],
              },
              {
                path: 'procurement',
                element: <ProcurementLayout />,
                children: [
                  { index: true, element: <ProcurementIndex /> },
                  guarded('procurement.view_order', [
                    { path: 'orders', element: <PurchaseOrdersPage /> },
                    { path: 'orders/:id', element: <PurchaseOrderDetailPage /> },
                  ]),
                  guarded('procurement.create_order', [
                    { path: 'orders/new', element: <PurchaseOrderEditPage /> },
                    { path: 'orders/:id/edit', element: <PurchaseOrderEditPage /> },
                  ]),
                  guarded('procurement.view_bill', [
                    { path: 'bills', element: <BillsPage /> },
                    { path: 'bills/:id', element: <BillDetailPage /> },
                  ]),
                  guarded('procurement.view_payment', [
                    { path: 'payments', element: <SupplierPaymentsPage /> },
                  ]),
                  guarded('procurement.view_supplier', [
                    { path: 'suppliers', element: <SuppliersPage /> },
                  ]),
                  // Requesters, viewers and approvers all use this page; the API filters rows.
                  { path: 'requests', element: <PurchaseRequestsPage /> },
                ],
              },
              { path: 'reports', element: <ReportsHomePage /> },
              { path: 'reports/:slug', element: <ReportViewerPage /> },
              {
                path: 'projects',
                element: <ProjectsLayout />,
                children: [
                  { index: true, element: <ProjectsIndex /> },
                  guarded('projects.view_project', [
                    { path: 'all', element: <ProjectsPage /> },
                    { path: 'all/:id', element: <ProjectDetailPage /> },
                    { path: 'my-tasks', element: <MyTasksPage /> },
                  ]),
                  { path: 'time', element: <TimeEntriesPage /> },
                ],
              },
              {
                path: 'hr',
                element: <HrLayout />,
                children: [
                  { index: true, element: <HrIndex /> },
                  { path: 'me', element: <MyHrPage /> },
                  guarded('hr.view_employee', [
                    { path: 'employees', element: <EmployeesPage /> },
                    { path: 'employees/:id', element: <EmployeeDetailPage /> },
                    { path: 'organization', element: <OrgStructurePage /> },
                  ]),
                  { path: 'leave', element: <LeaveRequestsPage /> },
                  { path: 'leave-types', element: <LeaveTypesPage /> },
                  guarded('hr.view_salary', [
                    { path: 'payroll', element: <PayrollRunsPage /> },
                    { path: 'payroll/:id', element: <PayrollRunDetailPage /> },
                  ]),
                  guarded('hr.manage_payroll', [
                    { path: 'salary-components', element: <SalaryComponentsPage /> },
                  ]),
                ],
              },
              {
                path: 'automation',
                element: <AutomationLayout />,
                children: [
                  { index: true, element: <AutomationIndex /> },
                  guarded('automation.manage_webhooks', [
                    { path: 'webhooks', element: <WebhooksPage /> },
                  ]),
                  guarded('automation.view_logs', [
                    { path: 'deliveries', element: <WebhookDeliveriesPage /> },
                    { path: 'events', element: <EventsPage /> },
                    { path: 'inbound', element: <InboundEventsPage /> },
                  ]),
                  guarded('automation.manage_api_keys', [
                    { path: 'api-keys', element: <ApiKeysPage /> },
                  ]),
                ],
              },
              guarded('ai.use_assistant', [{ path: 'assistant', element: <AssistantPage /> }]),
              { path: '*', element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
]

export const router = createBrowserRouter(routes)
