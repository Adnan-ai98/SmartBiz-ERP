import { FirstAllowedTab } from '@/components/layout/FirstAllowedTab'
import { ModuleLayout, type ModuleTab } from '@/components/layout/ModuleLayout'

const INVENTORY_TABS: ModuleTab[] = [
  { to: '/inventory/products', label: 'Products', anyOf: ['inventory.view_product'] },
  { to: '/inventory/stock', label: 'Stock levels', anyOf: ['inventory.view_stock'] },
  { to: '/inventory/movements', label: 'Movements', anyOf: ['inventory.view_stock'] },
  { to: '/inventory/warehouses', label: 'Warehouses', anyOf: ['inventory.view_stock'] },
  { to: '/inventory/categories', label: 'Categories', anyOf: ['inventory.view_product'] },
  { to: '/inventory/valuation', label: 'Valuation', anyOf: ['inventory.view_valuation'] },
]

const FINANCE_TABS: ModuleTab[] = [
  { to: '/finance/accounts', label: 'Chart of accounts', anyOf: ['finance.view_accounts'] },
  { to: '/finance/journal', label: 'Journal', anyOf: ['finance.view_journal'] },
  { to: '/finance/trial-balance', label: 'Trial balance', anyOf: ['finance.view_reports'] },
  { to: '/finance/profit-and-loss', label: 'Profit & loss', anyOf: ['finance.view_reports'] },
  { to: '/finance/balance-sheet', label: 'Balance sheet', anyOf: ['finance.view_reports'] },
  { to: '/finance/ar-aging', label: 'Receivables aging', anyOf: ['finance.view_receivables'] },
  { to: '/finance/ap-aging', label: 'Payables aging', anyOf: ['finance.view_payables'] },
  {
    to: '/finance/inventory-reconciliation',
    label: 'Inventory check',
    anyOf: ['finance.view_reports'],
  },
  { to: '/finance/subledgers', label: 'Subledger check', anyOf: ['finance.view_reports'] },
  { to: '/finance/periods', label: 'Periods', anyOf: ['finance.view_journal'] },
  { to: '/finance/tax-rates', label: 'Tax rates', anyOf: ['finance.view_accounts'] },
  { to: '/finance/payment-methods', label: 'Payment methods', anyOf: ['finance.view_accounts'] },
]

const CRM_TABS: ModuleTab[] = [
  { to: '/crm/customers', label: 'Customers', anyOf: ['crm.view_customer'] },
  { to: '/crm/leads', label: 'Leads', anyOf: ['crm.view_lead'] },
  { to: '/crm/opportunities', label: 'Pipeline', anyOf: ['crm.view_opportunity'] },
  { to: '/crm/activities', label: 'Activities', anyOf: ['crm.view_activity'] },
]

const SALES_TABS: ModuleTab[] = [
  { to: '/sales/orders', label: 'Orders', anyOf: ['sales.view_order'] },
  { to: '/sales/quotations', label: 'Quotations', anyOf: ['sales.view_order'] },
  { to: '/sales/invoices', label: 'Invoices', anyOf: ['sales.view_invoice'] },
  { to: '/sales/payments', label: 'Payments', anyOf: ['sales.view_payment'] },
  { to: '/sales/deliveries', label: 'Deliveries & returns', anyOf: ['sales.view_delivery'] },
]

const PROCUREMENT_TABS: ModuleTab[] = [
  { to: '/procurement/orders', label: 'Purchase orders', anyOf: ['procurement.view_order'] },
  { to: '/procurement/bills', label: 'Bills', anyOf: ['procurement.view_bill'] },
  { to: '/procurement/payments', label: 'Payments', anyOf: ['procurement.view_payment'] },
  { to: '/procurement/suppliers', label: 'Suppliers', anyOf: ['procurement.view_supplier'] },
  {
    to: '/procurement/requests',
    label: 'Purchase requests',
    anyOf: [
      'procurement.view_purchase_request',
      'procurement.create_purchase_request',
      'procurement.approve_purchase_request',
    ],
  },
]

const HR_TABS: ModuleTab[] = [
  { to: '/hr/me', label: 'My HR', anyOf: [] },
  { to: '/hr/employees', label: 'Employees', anyOf: ['hr.view_employee'] },
  { to: '/hr/organization', label: 'Departments', anyOf: ['hr.view_employee'] },
  {
    to: '/hr/leave',
    label: 'Leave requests',
    anyOf: ['hr.view_leave', 'hr.approve_leave', 'hr.manage_leave'],
  },
  { to: '/hr/leave-types', label: 'Leave types', anyOf: ['hr.view_leave', 'hr.manage_leave'] },
  { to: '/hr/payroll', label: 'Payroll', anyOf: ['hr.view_salary'] },
  { to: '/hr/salary-components', label: 'Salary components', anyOf: ['hr.manage_payroll'] },
]

const AUTOMATION_TABS: ModuleTab[] = [
  { to: '/automation/webhooks', label: 'Webhooks', anyOf: ['automation.manage_webhooks'] },
  { to: '/automation/deliveries', label: 'Deliveries', anyOf: ['automation.view_logs'] },
  { to: '/automation/events', label: 'Events', anyOf: ['automation.view_logs'] },
  { to: '/automation/api-keys', label: 'API keys', anyOf: ['automation.manage_api_keys'] },
  { to: '/automation/inbound', label: 'Inbound calls', anyOf: ['automation.view_logs'] },
]

const PROJECT_TABS: ModuleTab[] = [
  { to: '/projects/all', label: 'Projects', anyOf: ['projects.view_project'] },
  { to: '/projects/my-tasks', label: 'My tasks', anyOf: ['projects.view_project'] },
  { to: '/projects/time', label: 'Time', anyOf: ['projects.log_time', 'projects.view_all_time'] },
]

export const ProjectsLayout = () => <ModuleLayout title="Projects" tabs={PROJECT_TABS} />
export const ProjectsIndex = () => <FirstAllowedTab tabs={PROJECT_TABS} />
export const SalesLayout = () => <ModuleLayout title="Sales" tabs={SALES_TABS} />
export const ProcurementLayout = () => <ModuleLayout title="Procurement" tabs={PROCUREMENT_TABS} />
export const SalesIndex = () => <FirstAllowedTab tabs={SALES_TABS} />
export const ProcurementIndex = () => <FirstAllowedTab tabs={PROCUREMENT_TABS} />
export const InventoryLayout = () => <ModuleLayout title="Inventory" tabs={INVENTORY_TABS} />
export const FinanceLayout = () => <ModuleLayout title="Finance" tabs={FINANCE_TABS} />
export const CrmLayout = () => <ModuleLayout title="CRM" tabs={CRM_TABS} />
export const InventoryIndex = () => <FirstAllowedTab tabs={INVENTORY_TABS} />
export const FinanceIndex = () => <FirstAllowedTab tabs={FINANCE_TABS} />
export const CrmIndex = () => <FirstAllowedTab tabs={CRM_TABS} />
export const HrLayout = () => <ModuleLayout title="HR & Payroll" tabs={HR_TABS} />
export const HrIndex = () => <FirstAllowedTab tabs={HR_TABS} />
export const AutomationLayout = () => <ModuleLayout title="Automation" tabs={AUTOMATION_TABS} />
export const AutomationIndex = () => <FirstAllowedTab tabs={AUTOMATION_TABS} />
