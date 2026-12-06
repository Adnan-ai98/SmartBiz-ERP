import {
  BarChart3,
  Bot,
  Boxes,
  Briefcase,
  FolderKanban,
  Handshake,
  LayoutDashboard,
  Landmark,
  Settings,
  ShoppingCart,
  Truck,
  Users,
  Workflow,
  type LucideIcon,
} from 'lucide-react'

export interface NavItem {
  label: string
  to: string
  icon: LucideIcon
  /** Phase in which the module is built; later phases show as "soon". */
  phase: number
  /** Any one of these permission codes shows the item (empty = everyone). */
  anyOf?: string[]
}

// One entry per module from the approved requirements. Items appear as
// "coming in phase N" until the module ships, so the shell never lies about
// what exists.
export const NAV_ITEMS: NavItem[] = [
  { label: 'Dashboard', to: '/', icon: LayoutDashboard, phase: 1 },
  {
    label: 'Inventory',
    to: '/inventory',
    icon: Boxes,
    phase: 3,
    anyOf: ['inventory.view_product', 'inventory.view_stock'],
  },
  {
    label: 'CRM',
    to: '/crm',
    icon: Handshake,
    phase: 3,
    anyOf: ['crm.view_customer', 'crm.view_lead', 'crm.view_opportunity', 'crm.view_activity'],
  },
  {
    label: 'Sales',
    to: '/sales',
    icon: ShoppingCart,
    phase: 4,
    anyOf: ['sales.view_order', 'sales.view_invoice', 'sales.view_payment', 'sales.view_delivery'],
  },
  {
    label: 'Procurement',
    to: '/procurement',
    icon: Truck,
    phase: 4,
    anyOf: [
      'procurement.view_order',
      'procurement.view_bill',
      'procurement.view_payment',
      'procurement.view_supplier',
    ],
  },
  {
    label: 'Finance',
    to: '/finance',
    icon: Landmark,
    phase: 3,
    anyOf: ['finance.view_accounts', 'finance.view_journal', 'finance.view_reports'],
  },
  { label: 'HR & Payroll', to: '/hr', icon: Users, phase: 5 },
  {
    label: 'Automation',
    to: '/automation',
    icon: Workflow,
    phase: 6,
    anyOf: ['automation.manage_webhooks', 'automation.view_logs', 'automation.manage_api_keys'],
  },
  {
    label: 'Projects',
    to: '/projects',
    icon: FolderKanban,
    phase: 7,
    anyOf: ['projects.view_project', 'projects.log_time'],
  },
  { label: 'Reports', to: '/reports', icon: BarChart3, phase: 7 },
  { label: 'AI Assistant', to: '/assistant', icon: Bot, phase: 6, anyOf: ['ai.use_assistant'] },
  {
    label: 'Administration',
    to: '/admin',
    icon: Settings,
    phase: 2,
    anyOf: [
      'admin.view_organization',
      'admin.view_members',
      'admin.manage_roles',
      'admin.view_audit_log',
    ],
  },
]

export const CURRENT_PHASE = 8
export const BriefcaseIcon = Briefcase
