import { useQuery } from '@tanstack/react-query'
import type { Amount } from '@/features/finance/api'
import { api, type Paginated } from '@/lib/api'

export interface EmployeeRef {
  id: string
  employee_code: string
  name: string
}

export interface Department {
  id: string
  name: string
  manager: string | null
  manager_name: string | null
  employee_count: number
}

export interface Designation {
  id: string
  title: string
}

export type EmploymentType = 'full_time' | 'part_time' | 'contract' | 'intern'
export type EmployeeStatus = 'onboarding' | 'active' | 'on_leave' | 'exited'

export interface Employee {
  id: string
  employee_code: string
  first_name: string
  last_name: string
  full_name: string
  work_email: string
  phone: string
  department: string | null
  department_name: string | null
  designation: string | null
  designation_title: string | null
  manager: string | null
  manager_name: string | null
  user: string | null
  user_email: string | null
  date_of_joining: string
  date_of_exit: string | null
  employment_type: EmploymentType
  status: EmployeeStatus
  created_at: string
}

export interface LeaveType {
  id: string
  name: string
  annual_allocation: string
  is_paid: boolean
  is_active: boolean
}

export type LeaveStatus = 'pending' | 'approved' | 'rejected' | 'cancelled'

export interface LeaveRequest {
  id: string
  employee: EmployeeRef
  leave_type: { id: string; name: string; is_paid: boolean }
  start_date: string
  end_date: string
  days: string
  reason: string
  status: LeaveStatus
  approver: string | null
  decided_at: string | null
  decision_comment: string
  created_at: string
}

export interface LeaveBalance {
  leave_type: { id: string; name: string; is_paid: boolean }
  year: number
  allocation: Amount | null
  approved: Amount
  pending: Amount
  available: Amount | null
}

export type ComponentType = 'earning' | 'deduction'
export type CalcType = 'fixed' | 'percent_of_basic'

export interface SalaryComponent {
  id: string
  name: string
  component_type: ComponentType
  calc_type: CalcType
  liability_account: string | null
  is_active: boolean
}

export interface SalaryStructure {
  id: string
  effective_from: string
  basic_monthly: string
  lines: {
    id: string
    component: { id: string; name: string; component_type: ComponentType; calc_type: CalcType }
    amount_or_percent: string
  }[]
  created_at: string
}

export type PayrollStatus = 'draft' | 'computed' | 'approved' | 'posted'

export interface EntryRef {
  id: string
  number: string
}

export interface PayrollRun {
  id: string
  period_start: string
  period_end: string
  status: PayrollStatus
  total_gross: string
  total_deductions: string
  total_net: string
  employee_count: number
  computed_at: string | null
  approved_by: string | null
  approved_at: string | null
  posted_at: string | null
  journal_entry: EntryRef | null
  paid_at: string | null
  payment_date: string | null
  payment_entry: EntryRef | null
  created_at: string
}

export interface PayslipRow {
  component: string
  type: ComponentType
  calc: CalcType
  rate: string
  amount: string
}

export interface Payslip {
  id: string
  payroll_run: string
  employee: EmployeeRef
  period_start: string
  period_end: string
  run_status: PayrollStatus
  basic: string
  gross: string
  deductions: string
  net: string
  paid_days: string
  period_days: number
  breakdown: {
    structure_effective_from?: string
    basic_monthly?: string
    employed_days?: string
    unpaid_leave_days?: string
    earnings?: PayslipRow[]
    deductions?: PayslipRow[]
    employee?: {
      code: string
      name: string
      department: string | null
      designation: string | null
    }
  }
}

type Filters = Record<string, string | number>

export const HR_CHANGED = [['hr'], ['finance']] as const

export const hrKeys = {
  all: ['hr'] as const,
  departments: ['hr', 'departments'] as const,
  designations: ['hr', 'designations'] as const,
  employees: (f: Filters) => ['hr', 'employees', f] as const,
  employee: (id: string) => ['hr', 'employee', id] as const,
  balances: (id: string, year: number) => ['hr', 'balances', id, year] as const,
  structures: (id: string) => ['hr', 'structures', id] as const,
  leaveTypes: ['hr', 'leave-types'] as const,
  leaveRequests: (f: Filters) => ['hr', 'leave-requests', f] as const,
  components: ['hr', 'components'] as const,
  runs: (f: Filters) => ['hr', 'runs', f] as const,
  run: (id: string) => ['hr', 'run', id] as const,
  payslips: (f: Filters) => ['hr', 'payslips', f] as const,
  me: ['hr', 'me'] as const,
  myPayslips: ['hr', 'me', 'payslips'] as const,
  myLeave: ['hr', 'me', 'leave'] as const,
  myBalances: ['hr', 'me', 'balances'] as const,
}

export const useDepartments = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.departments,
    queryFn: () => api.get<Department[]>('hr/departments/'),
    enabled,
  })

export const useDesignations = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.designations,
    queryFn: () => api.get<Designation[]>('hr/designations/'),
    enabled,
  })

export const useEmployees = (f: Filters, enabled = true) =>
  useQuery({
    queryKey: hrKeys.employees(f),
    queryFn: () => api.get<Paginated<Employee>>('hr/employees/', { query: f }),
    enabled,
  })

export const useEmployee = (id: string) =>
  useQuery({
    queryKey: hrKeys.employee(id),
    queryFn: () => api.get<Employee>(`hr/employees/${id}/`),
  })

export const useLeaveBalances = (id: string, year: number, enabled = true) =>
  useQuery({
    queryKey: hrKeys.balances(id, year),
    queryFn: () =>
      api.get<LeaveBalance[]>(`hr/employees/${id}/leave-balances/`, { query: { year } }),
    enabled,
  })

export const useSalaryStructures = (id: string, enabled = true) =>
  useQuery({
    queryKey: hrKeys.structures(id),
    queryFn: () => api.get<SalaryStructure[]>(`hr/employees/${id}/salary-structures/`),
    enabled,
  })

export const useLeaveTypes = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.leaveTypes,
    queryFn: () => api.get<LeaveType[]>('hr/leave-types/'),
    enabled,
  })

export const useLeaveRequests = (f: Filters) =>
  useQuery({
    queryKey: hrKeys.leaveRequests(f),
    queryFn: () => api.get<Paginated<LeaveRequest>>('hr/leave-requests/', { query: f }),
  })

export const useSalaryComponents = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.components,
    queryFn: () => api.get<SalaryComponent[]>('hr/salary-components/'),
    enabled,
  })

export const usePayrollRuns = (f: Filters) =>
  useQuery({
    queryKey: hrKeys.runs(f),
    queryFn: () => api.get<Paginated<PayrollRun>>('hr/payroll-runs/', { query: f }),
  })

export const usePayrollRun = (id: string) =>
  useQuery({
    queryKey: hrKeys.run(id),
    queryFn: () => api.get<PayrollRun>(`hr/payroll-runs/${id}/`),
  })

export const usePayslips = (f: Filters, enabled = true) =>
  useQuery({
    queryKey: hrKeys.payslips(f),
    queryFn: () => api.get<Paginated<Payslip>>('hr/payslips/', { query: f }),
    enabled,
  })

export const useMyProfile = () =>
  useQuery({ queryKey: hrKeys.me, queryFn: () => api.get<Employee>('hr/me/'), retry: false })

export const useMyPayslips = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.myPayslips,
    queryFn: () => api.get<Payslip[]>('hr/me/payslips/'),
    enabled,
  })

export const useMyLeaveRequests = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.myLeave,
    queryFn: () => api.get<LeaveRequest[]>('hr/me/leave-requests/'),
    enabled,
  })

export const useMyLeaveBalances = (enabled = true) =>
  useQuery({
    queryKey: hrKeys.myBalances,
    queryFn: () => api.get<LeaveBalance[]>('hr/me/leave-balances/'),
    enabled,
  })

export const EMPLOYMENT_TYPES: { value: EmploymentType; label: string }[] = [
  { value: 'full_time', label: 'Full time' },
  { value: 'part_time', label: 'Part time' },
  { value: 'contract', label: 'Contract' },
  { value: 'intern', label: 'Intern' },
]

export const EMPLOYEE_STATUS: Record<EmployeeStatus, string> = {
  onboarding: 'Onboarding',
  active: 'Active',
  on_leave: 'On leave',
  exited: 'Exited',
}

export const PAYROLL_STEPS: PayrollStatus[] = ['draft', 'computed', 'approved', 'posted']
