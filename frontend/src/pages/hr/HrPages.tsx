import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EmptyRow, PageToolbar, Pager } from '@/components/common/PageToolbar'
import { StatusBadge } from '@/components/documents/DocumentParts'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  EMPLOYEE_STATUS,
  EMPLOYMENT_TYPES,
  HR_CHANGED,
  PAYROLL_STEPS,
  useDepartments,
  useDesignations,
  useEmployee,
  useEmployees,
  useLeaveBalances,
  useLeaveRequests,
  useLeaveTypes,
  useMyLeaveBalances,
  useMyLeaveRequests,
  useMyPayslips,
  useMyProfile,
  usePayrollRun,
  usePayrollRuns,
  usePayslips,
  useSalaryComponents,
  useSalaryStructures,
  type Department,
  type Designation,
  type Employee,
  type LeaveBalance,
  type LeaveRequest,
  type LeaveType,
  type Payslip,
  type SalaryComponent,
} from '@/features/hr/api'
import { useFormat } from '@/hooks/useFormat'
import { api, ApiError } from '@/lib/api'
import { useActionKey } from '@/lib/documents'
import { todayIn } from '@/lib/errors'
import { useInvalidatingMutation } from '@/lib/mutation'
import {
  CommentDialog,
  ComponentDialog,
  DepartmentDialog,
  DesignationDialog,
  EmployeeDialog,
  LeaveRequestDialog,
  LeaveTypeDialog,
  OffboardDialog,
  PayrollPayDialog,
  PayrollRunDialog,
  SalaryStructureDialog,
} from './HrDialogs'

const PAGE_SIZE = 25

const LEAVE_TONE = {
  pending: 'warning',
  approved: 'success',
  rejected: 'danger',
  cancelled: 'neutral',
} as const

const STATUS_TONE = {
  onboarding: 'info',
  active: 'success',
  on_leave: 'warning',
  exited: 'neutral',
} as const

// ------------------------------------------------------------------ employees
export function EmployeesPage() {
  const { can } = useAuth()
  const departments = useDepartments()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('current')
  const [department, setDepartment] = useState('')
  const [pageNo, setPageNo] = useState(1)
  const [creating, setCreating] = useState(false)
  const list = useEmployees({ search, status, department, page: pageNo })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('hr.manage_employee') && (
            <Button onClick={() => setCreating(true)}>New employee</Button>
          )
        }
      >
        <Field label="Search" htmlFor="emp-search">
          <Input
            id="emp-search"
            placeholder="Name, code or email"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPageNo(1)
            }}
          />
        </Field>
        <Field label="Status" htmlFor="emp-status-filter">
          <Select
            id="emp-status-filter"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setPageNo(1)
            }}
          >
            <option value="current">Current staff</option>
            <option value="exited">Former staff</option>
            <option value="all">Everyone</option>
          </Select>
        </Field>
        <Field label="Department" htmlFor="emp-dept-filter">
          <Select
            id="emp-dept-filter"
            value={department}
            onChange={(e) => {
              setDepartment(e.target.value)
              setPageNo(1)
            }}
          >
            <option value="">All departments</option>
            {departments.data?.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </Select>
        </Field>
      </PageToolbar>
      <ErrorAlert error={list.error} />
      <Table>
        <thead>
          <tr>
            <Th className="w-28">Code</Th>
            <Th>Name</Th>
            <Th>Department</Th>
            <Th>Designation</Th>
            <Th>Manager</Th>
            <Th>Joined</Th>
            <Th>Status</Th>
          </tr>
        </thead>
        <tbody>
          {list.data?.results.map((e) => (
            <tr key={e.id}>
              <Td className="font-mono text-xs">{e.employee_code}</Td>
              <Td>
                <Link to={`/hr/employees/${e.id}`}>{e.full_name}</Link>
              </Td>
              <Td>{e.department_name}</Td>
              <Td>{e.designation_title}</Td>
              <Td>{e.manager_name}</Td>
              <JoinedCell date={e.date_of_joining} />
              <Td>
                <Badge tone={STATUS_TONE[e.status]}>{EMPLOYEE_STATUS[e.status]}</Badge>
              </Td>
            </tr>
          ))}
          {list.data?.results.length === 0 && <EmptyRow cols={7}>No employees found.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={PAGE_SIZE} onPage={setPageNo} />
      {creating && <EmployeeDialog onClose={() => setCreating(false)} />}
    </div>
  )
}

function JoinedCell({ date }: { date: string }) {
  const fmt = useFormat()
  return <Td>{fmt.date(date)}</Td>
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children || '—'}</dd>
    </div>
  )
}

export function EmployeeDetailPage() {
  const { id = '' } = useParams()
  const { can, organization } = useAuth()
  const fmt = useFormat()
  const emp = useEmployee(id)
  const year = Number(todayIn(organization?.timezone).slice(0, 4))
  const balances = useLeaveBalances(id, year, can('hr.view_leave'))
  const structures = useSalaryStructures(id, can('hr.view_salary'))
  const payslips = usePayslips({ employee: id }, can('hr.view_salary'))
  const [dialog, setDialog] = useState<'edit' | 'offboard' | 'salary' | null>(null)
  const [slip, setSlip] = useState<Payslip | null>(null)
  const e = emp.data
  if (emp.error) return <ErrorAlert error={emp.error} />
  if (!e) return null
  const manage = can('hr.manage_employee')
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/hr/employees" className="text-sm text-muted-foreground">
            ← Employees
          </Link>
          <h2 className="text-xl font-semibold">
            {e.full_name}{' '}
            <span className="font-mono text-sm text-muted-foreground">{e.employee_code}</span>
          </h2>
          <Badge tone={STATUS_TONE[e.status]}>{EMPLOYEE_STATUS[e.status]}</Badge>
        </div>
        {manage && e.status !== 'exited' && (
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => setDialog('edit')}>
              Edit
            </Button>
            <Button variant="outline" onClick={() => setDialog('offboard')}>
              Offboard
            </Button>
          </div>
        )}
      </div>
      <Card>
        <CardContent className="grid gap-4 pt-5 sm:grid-cols-3">
          <Detail label="Department">{e.department_name}</Detail>
          <Detail label="Designation">{e.designation_title}</Detail>
          <Detail label="Manager">{e.manager_name}</Detail>
          <Detail label="Work email">{e.work_email}</Detail>
          <Detail label="Phone">{e.phone}</Detail>
          <Detail label="Login">{e.user_email}</Detail>
          <Detail label="Employment type">
            {EMPLOYMENT_TYPES.find((t) => t.value === e.employment_type)?.label}
          </Detail>
          <Detail label="Joined">{fmt.date(e.date_of_joining)}</Detail>
          <Detail label="Left">{e.date_of_exit ? fmt.date(e.date_of_exit) : ''}</Detail>
        </CardContent>
      </Card>
      {balances.data && (
        <section className="space-y-2">
          <h3 className="font-semibold">Leave balances {year}</h3>
          <BalancesTable rows={balances.data} />
        </section>
      )}
      {can('hr.view_salary') && (
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">Salary history</h3>
            {can('hr.manage_payroll') && e.status !== 'exited' && (
              <Button size="sm" variant="outline" onClick={() => setDialog('salary')}>
                New salary
              </Button>
            )}
          </div>
          <ErrorAlert error={structures.error} />
          <Table>
            <thead>
              <tr>
                <Th>Effective from</Th>
                <Th className="text-right">Basic per month</Th>
                <Th>Components</Th>
              </tr>
            </thead>
            <tbody>
              {structures.data?.map((s) => (
                <tr key={s.id}>
                  <Td>{fmt.date(s.effective_from)}</Td>
                  <Td className="text-right tabular-nums">{fmt.money(s.basic_monthly)}</Td>
                  <Td className="text-sm">
                    {s.lines
                      .map(
                        (l) =>
                          `${l.component.name} ${
                            l.component.calc_type === 'fixed'
                              ? fmt.money(l.amount_or_percent)
                              : `${Number(l.amount_or_percent)}%`
                          }`,
                      )
                      .join(', ')}
                  </Td>
                </tr>
              ))}
              {structures.data?.length === 0 && (
                <EmptyRow cols={3}>No salary set yet, so payroll skips this person.</EmptyRow>
              )}
            </tbody>
          </Table>
          {payslips.data && payslips.data.results.length > 0 && (
            <>
              <h3 className="pt-2 font-semibold">Payslips</h3>
              <PayslipTable rows={payslips.data.results} onOpen={setSlip} />
            </>
          )}
        </section>
      )}
      {dialog === 'edit' && <EmployeeDialog employee={e} onClose={() => setDialog(null)} />}
      {dialog === 'offboard' && <OffboardDialog employee={e} onClose={() => setDialog(null)} />}
      {dialog === 'salary' && (
        <SalaryStructureDialog employee={e} onClose={() => setDialog(null)} />
      )}
      {slip && <PayslipDialog slip={slip} onClose={() => setSlip(null)} />}
    </div>
  )
}

function BalancesTable({ rows }: { rows: LeaveBalance[] }) {
  const fmt = useFormat()
  return (
    <Table aria-label="Leave balances">
      <thead>
        <tr>
          <Th>Leave type</Th>
          <Th className="text-right">Allowed</Th>
          <Th className="text-right">Taken</Th>
          <Th className="text-right">Pending</Th>
          <Th className="text-right">Available</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((b) => (
          <tr key={b.leave_type.id}>
            <Td>
              {b.leave_type.name}
              {!b.leave_type.is_paid && (
                <span className="ml-2 text-xs text-muted-foreground">unpaid</span>
              )}
            </Td>
            <Td className="text-right tabular-nums">
              {b.allocation === null ? 'No limit' : fmt.qty(b.allocation)}
            </Td>
            <Td className="text-right tabular-nums">{fmt.qty(b.approved)}</Td>
            <Td className="text-right tabular-nums">{fmt.qty(b.pending)}</Td>
            <Td className="text-right font-medium tabular-nums">
              {b.available === null ? '—' : fmt.qty(b.available)}
            </Td>
          </tr>
        ))}
        {rows.length === 0 && <EmptyRow cols={5}>No leave types set up.</EmptyRow>}
      </tbody>
    </Table>
  )
}

// ------------------------------------------------------------------ org structure
export function OrgStructurePage() {
  const { can } = useAuth()
  const departments = useDepartments()
  const designations = useDesignations()
  const manage = can('hr.manage_org_structure')
  const [dept, setDept] = useState<Department | 'new' | null>(null)
  const [desig, setDesig] = useState<Designation | 'new' | null>(null)
  const remove = useInvalidatingMutation((path: string) => api.delete(path), HR_CHANGED)
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">Departments</h2>
          {manage && (
            <Button size="sm" onClick={() => setDept('new')}>
              New department
            </Button>
          )}
        </div>
        <ErrorAlert error={departments.error ?? remove.error} />
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Head</Th>
              <Th className="text-right">People</Th>
              {manage && <Th />}
            </tr>
          </thead>
          <tbody>
            {departments.data?.map((d) => (
              <tr key={d.id}>
                <Td>{d.name}</Td>
                <Td>{d.manager_name}</Td>
                <Td className="text-right tabular-nums">{d.employee_count}</Td>
                {manage && (
                  <Td className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => setDept(d)}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => remove.mutate(`hr/departments/${d.id}/`)}
                    >
                      Delete
                    </Button>
                  </Td>
                )}
              </tr>
            ))}
            {departments.data?.length === 0 && <EmptyRow cols={4}>No departments yet.</EmptyRow>}
          </tbody>
        </Table>
      </section>
      <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">Designations</h2>
          {manage && (
            <Button size="sm" onClick={() => setDesig('new')}>
              New designation
            </Button>
          )}
        </div>
        <Table>
          <thead>
            <tr>
              <Th>Title</Th>
              {manage && <Th />}
            </tr>
          </thead>
          <tbody>
            {designations.data?.map((d) => (
              <tr key={d.id}>
                <Td>{d.title}</Td>
                {manage && (
                  <Td className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => setDesig(d)}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => remove.mutate(`hr/designations/${d.id}/`)}
                    >
                      Delete
                    </Button>
                  </Td>
                )}
              </tr>
            ))}
            {designations.data?.length === 0 && <EmptyRow cols={2}>No designations yet.</EmptyRow>}
          </tbody>
        </Table>
      </section>
      {dept && (
        <DepartmentDialog
          department={dept === 'new' ? undefined : dept}
          onClose={() => setDept(null)}
        />
      )}
      {desig && (
        <DesignationDialog
          designation={desig === 'new' ? undefined : desig}
          onClose={() => setDesig(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ leave

function LeaveTable({
  rows,
  myEmployeeId,
  showEmployee = true,
  canDecide,
}: {
  rows: LeaveRequest[]
  myEmployeeId?: string
  showEmployee?: boolean
  canDecide: (r: LeaveRequest) => boolean
}) {
  const fmt = useFormat()
  const decide = useInvalidatingMutation(
    (v: { id: string; action: 'approve' | 'reject' | 'cancel'; comment?: string }) =>
      api.post(`hr/leave-requests/${v.id}/${v.action}/`, { comment: v.comment ?? '' }),
    HR_CHANGED,
  )
  const [rejecting, setRejecting] = useState<LeaveRequest | null>(null)
  const cols = showEmployee ? 7 : 6
  return (
    <>
      <ErrorAlert error={rejecting ? null : decide.error} />
      <Table>
        <thead>
          <tr>
            {showEmployee && <Th>Employee</Th>}
            <Th>Type</Th>
            <Th>Dates</Th>
            <Th className="text-right">Days</Th>
            <Th>Reason</Th>
            <Th>Status</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const own = r.employee.id === myEmployeeId
            const pending = r.status === 'pending'
            return (
              <tr key={r.id}>
                {showEmployee && <Td>{r.employee.name}</Td>}
                <Td>{r.leave_type.name}</Td>
                <Td className="text-sm">
                  {fmt.date(r.start_date)}
                  {r.end_date !== r.start_date && ` to ${fmt.date(r.end_date)}`}
                </Td>
                <Td className="text-right tabular-nums">{fmt.qty(r.days)}</Td>
                <Td className="text-sm">
                  {r.reason}
                  {r.decision_comment && (
                    <span className="block text-xs text-muted-foreground">
                      {r.approver}: {r.decision_comment}
                    </span>
                  )}
                </Td>
                <Td>
                  <Badge tone={LEAVE_TONE[r.status]}>{r.status}</Badge>
                </Td>
                <Td className="whitespace-nowrap text-right">
                  {pending && !own && canDecide(r) && (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={decide.isPending}
                        onClick={() => decide.mutate({ id: r.id, action: 'approve' })}
                      >
                        Approve
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setRejecting(r)}>
                        Reject
                      </Button>
                    </>
                  )}
                  {own && (pending || r.status === 'approved') && (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={decide.isPending}
                      onClick={() => decide.mutate({ id: r.id, action: 'cancel' })}
                    >
                      Cancel
                    </Button>
                  )}
                </Td>
              </tr>
            )
          })}
          {rows.length === 0 && <EmptyRow cols={cols}>No leave requests.</EmptyRow>}
        </tbody>
      </Table>
      {rejecting && (
        <CommentDialog
          title={`Reject leave for ${rejecting.employee.name}`}
          label="Reason (shown to the employee)"
          required
          submitLabel="Reject"
          error={decide.error}
          pending={decide.isPending}
          onSubmit={(comment) =>
            decide.mutateAsync({ id: rejecting.id, action: 'reject', comment })
          }
          onClose={() => {
            decide.reset()
            setRejecting(null)
          }}
        />
      )}
    </>
  )
}

export function LeaveRequestsPage() {
  const { can } = useAuth()
  const me = useMyProfile()
  const [status, setStatus] = useState('pending')
  const [pageNo, setPageNo] = useState(1)
  const [creating, setCreating] = useState(false)
  const list = useLeaveRequests({ status, page: pageNo })
  const approver = can('hr.approve_leave')
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('hr.manage_leave') && <Button onClick={() => setCreating(true)}>Record leave</Button>
        }
      >
        <Field label="Status" htmlFor="leave-status">
          <Select
            id="leave-status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setPageNo(1)
            }}
          >
            <option value="pending">Waiting for a decision</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="cancelled">Cancelled</option>
            <option value="">All</option>
          </Select>
        </Field>
      </PageToolbar>
      <ErrorAlert error={list.error} />
      <LeaveTable
        rows={list.data?.results ?? []}
        myEmployeeId={me.data?.id}
        canDecide={() => approver}
      />
      <Pager page={pageNo} count={list.data?.count ?? 0} pageSize={PAGE_SIZE} onPage={setPageNo} />
      {creating && <LeaveRequestDialog mine={false} onClose={() => setCreating(false)} />}
    </div>
  )
}

export function LeaveTypesPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const types = useLeaveTypes()
  const manage = can('hr.manage_leave')
  const [editing, setEditing] = useState<LeaveType | 'new' | null>(null)
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={manage && <Button onClick={() => setEditing('new')}>New leave type</Button>}
      >
        <p className="max-w-2xl text-sm text-muted-foreground">
          Allowances reset each calendar year. Approved unpaid leave reduces that month's salary.
        </p>
      </PageToolbar>
      <ErrorAlert error={types.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th className="text-right">Days per year</Th>
            <Th>Paid</Th>
            <Th>Status</Th>
            {manage && <Th />}
          </tr>
        </thead>
        <tbody>
          {types.data?.map((t) => (
            <tr key={t.id}>
              <Td>{t.name}</Td>
              <Td className="text-right tabular-nums">
                {Number(t.annual_allocation) ? fmt.qty(t.annual_allocation) : 'No limit'}
              </Td>
              <Td>{t.is_paid ? 'Paid' : 'Unpaid'}</Td>
              <Td>
                <Badge tone={t.is_active ? 'success' : 'neutral'}>
                  {t.is_active ? 'Active' : 'Inactive'}
                </Badge>
              </Td>
              {manage && (
                <Td className="text-right">
                  <Button size="sm" variant="ghost" onClick={() => setEditing(t)}>
                    Edit
                  </Button>
                </Td>
              )}
            </tr>
          ))}
          {types.data?.length === 0 && <EmptyRow cols={5}>No leave types yet.</EmptyRow>}
        </tbody>
      </Table>
      {editing && (
        <LeaveTypeDialog
          leaveType={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ payroll
export function SalaryComponentsPage() {
  const components = useSalaryComponents()
  const [editing, setEditing] = useState<SalaryComponent | 'new' | null>(null)
  return (
    <div className="space-y-4">
      <PageToolbar actions={<Button onClick={() => setEditing('new')}>New component</Button>}>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Earnings are added to basic pay; deductions are withheld and owed to the liability account
          you choose (for example income tax or provident fund).
        </p>
      </PageToolbar>
      <ErrorAlert error={components.error} />
      <Table>
        <thead>
          <tr>
            <Th>Name</Th>
            <Th>Type</Th>
            <Th>Calculated as</Th>
            <Th>Status</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {components.data?.map((c) => (
            <tr key={c.id}>
              <Td>{c.name}</Td>
              <Td>
                <Badge tone={c.component_type === 'earning' ? 'success' : 'warning'}>
                  {c.component_type}
                </Badge>
              </Td>
              <Td>{c.calc_type === 'fixed' ? 'Fixed amount' : 'Percent of basic'}</Td>
              <Td>{c.is_active ? 'Active' : 'Inactive'}</Td>
              <Td className="text-right">
                <Button size="sm" variant="ghost" onClick={() => setEditing(c)}>
                  Edit
                </Button>
              </Td>
            </tr>
          ))}
          {components.data?.length === 0 && <EmptyRow cols={5}>No components yet.</EmptyRow>}
        </tbody>
      </Table>
      {editing && (
        <ComponentDialog
          component={editing === 'new' ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  )
}

function Period({ start, end }: { start: string; end: string }) {
  const fmt = useFormat()
  return (
    <>
      {fmt.date(start)} to {fmt.date(end)}
    </>
  )
}

export function PayrollRunsPage() {
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const [pageNo, setPageNo] = useState(1)
  const [creating, setCreating] = useState(false)
  const runs = usePayrollRuns({ page: pageNo })
  return (
    <div className="space-y-4">
      <PageToolbar
        actions={
          can('hr.manage_payroll') && (
            <Button onClick={() => setCreating(true)}>New payroll run</Button>
          )
        }
      >
        <p className="max-w-2xl text-sm text-muted-foreground">
          Each run goes draft → computed → approved → posted to the ledger, then salaries are paid.
        </p>
      </PageToolbar>
      <ErrorAlert error={runs.error} />
      <Table>
        <thead>
          <tr>
            <Th>Period</Th>
            <Th>Status</Th>
            <Th className="text-right">Employees</Th>
            <Th className="text-right">Gross</Th>
            <Th className="text-right">Net</Th>
            <Th>Paid</Th>
          </tr>
        </thead>
        <tbody>
          {runs.data?.results.map((r) => (
            <tr key={r.id}>
              <Td>
                <Link to={`/hr/payroll/${r.id}`}>
                  <Period start={r.period_start} end={r.period_end} />
                </Link>
              </Td>
              <Td>
                <StatusBadge status={r.status} />
              </Td>
              <Td className="text-right tabular-nums">{r.employee_count}</Td>
              <Td className="text-right tabular-nums">{fmt.money(r.total_gross)}</Td>
              <Td className="text-right tabular-nums">{fmt.money(r.total_net)}</Td>
              <Td>{r.payment_date ? fmt.date(r.payment_date) : ''}</Td>
            </tr>
          ))}
          {runs.data?.results.length === 0 && <EmptyRow cols={6}>No payroll runs yet.</EmptyRow>}
        </tbody>
      </Table>
      <Pager page={pageNo} count={runs.data?.count ?? 0} pageSize={PAGE_SIZE} onPage={setPageNo} />
      {creating && (
        <PayrollRunDialog
          onClose={() => setCreating(false)}
          onCreated={(id) => void navigate(`/hr/payroll/${id}`)}
        />
      )}
    </div>
  )
}

export function PayrollRunDetailPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const fmt = useFormat()
  const navigate = useNavigate()
  const run = usePayrollRun(id)
  const slips = usePayslips({ payroll_run: id, page_size: 200 })
  const [key, nextKey] = useActionKey()
  const [paying, setPaying] = useState(false)
  const [slip, setSlip] = useState<Payslip | null>(null)
  const step = useInvalidatingMutation(
    (action: string) =>
      api.post(`hr/payroll-runs/${id}/${action}/`, undefined, {
        idempotencyKey: `${action}-${key}`,
      }),
    HR_CHANGED,
  )
  const remove = useInvalidatingMutation(() => api.delete(`hr/payroll-runs/${id}/`), HR_CHANGED)
  const r = run.data
  if (run.error) return <ErrorAlert error={run.error} />
  if (!r) return null
  const managePay = can('hr.manage_payroll')
  const approvePay = can('hr.approve_payroll')
  const act = (action: string) => step.mutate(action, { onSuccess: nextKey })
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/hr/payroll" className="text-sm text-muted-foreground">
            ← Payroll runs
          </Link>
          <h2 className="text-xl font-semibold">
            Payroll <Period start={r.period_start} end={r.period_end} />
          </h2>
          <ol className="mt-1 flex gap-2 text-xs" aria-label="Payroll steps">
            {PAYROLL_STEPS.map((s) => (
              <li key={s}>
                <Badge
                  tone={
                    s === r.status
                      ? 'info'
                      : PAYROLL_STEPS.indexOf(s) < PAYROLL_STEPS.indexOf(r.status)
                        ? 'success'
                        : 'neutral'
                  }
                >
                  {s}
                </Badge>
              </li>
            ))}
            <li>
              <Badge tone={r.paid_at ? 'success' : 'neutral'}>paid</Badge>
            </li>
          </ol>
        </div>
        <div className="flex flex-wrap gap-2">
          {managePay && (r.status === 'draft' || r.status === 'computed') && (
            <Button disabled={step.isPending} onClick={() => act('compute')}>
              {r.status === 'draft' ? 'Compute payslips' : 'Recompute'}
            </Button>
          )}
          {approvePay && r.status === 'computed' && (
            <Button disabled={step.isPending} onClick={() => act('approve')}>
              Approve
            </Button>
          )}
          {approvePay && r.status === 'approved' && (
            <Button variant="outline" disabled={step.isPending} onClick={() => act('reopen')}>
              Reopen
            </Button>
          )}
          {managePay && r.status === 'approved' && (
            <Button disabled={step.isPending} onClick={() => act('post')}>
              Post to ledger
            </Button>
          )}
          {managePay && r.status === 'posted' && !r.paid_at && (
            <Button onClick={() => setPaying(true)}>Pay salaries</Button>
          )}
          {managePay && r.status !== 'posted' && r.status !== 'approved' && (
            <Button
              variant="outline"
              disabled={remove.isPending}
              onClick={() =>
                remove.mutate(undefined, { onSuccess: () => void navigate('/hr/payroll') })
              }
            >
              Delete
            </Button>
          )}
        </div>
      </div>
      <ErrorAlert error={step.error ?? remove.error} />
      {r.status === 'posted' && (
        <Alert tone="info">
          Posted runs are locked. The salary expense was posted in{' '}
          {r.journal_entry && (
            <Link to={`/finance/journal/${r.journal_entry.id}`}>{r.journal_entry.number}</Link>
          )}
          {r.payment_entry && (
            <>
              {' '}
              and the payment in{' '}
              <Link to={`/finance/journal/${r.payment_entry.id}`}>{r.payment_entry.number}</Link>
            </>
          )}
          .
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-4">
        <SmallStat label="Employees" value={String(r.employee_count)} />
        <SmallStat label="Gross pay" value={fmt.money(r.total_gross)} />
        <SmallStat label="Deductions" value={fmt.money(r.total_deductions)} />
        <SmallStat label="Net pay" value={fmt.money(r.total_net)} />
      </div>
      <ErrorAlert error={slips.error} />
      <PayslipTable rows={slips.data?.results ?? []} onOpen={setSlip} showEmployee />
      {paying && <PayrollPayDialog runId={r.id} onClose={() => setPaying(false)} />}
      {slip && <PayslipDialog slip={slip} onClose={() => setSlip(null)} />}
    </div>
  )
}

function SmallStat({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardHeader>
        <CardDescription>{label}</CardDescription>
        <CardTitle className="text-lg tabular-nums">{value}</CardTitle>
      </CardHeader>
    </Card>
  )
}

function PayslipTable({
  rows,
  onOpen,
  showEmployee = false,
}: {
  rows: Payslip[]
  onOpen: (p: Payslip) => void
  showEmployee?: boolean
}) {
  const fmt = useFormat()
  return (
    <Table aria-label="Payslips">
      <thead>
        <tr>
          <Th>{showEmployee ? 'Employee' : 'Period'}</Th>
          <Th className="text-right">Paid days</Th>
          <Th className="text-right">Gross</Th>
          <Th className="text-right">Deductions</Th>
          <Th className="text-right">Net</Th>
          <Th />
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.id}>
            <Td>
              {showEmployee ? (
                p.employee.name
              ) : (
                <Period start={p.period_start} end={p.period_end} />
              )}
            </Td>
            <Td className="text-right tabular-nums">
              {fmt.qty(p.paid_days)} / {fmt.qty(p.period_days)}
            </Td>
            <Td className="text-right tabular-nums">{fmt.money(p.gross)}</Td>
            <Td className="text-right tabular-nums">{fmt.money(p.deductions)}</Td>
            <Td className="text-right font-medium tabular-nums">{fmt.money(p.net)}</Td>
            <Td className="text-right">
              <Button size="sm" variant="ghost" onClick={() => onOpen(p)}>
                View
              </Button>
            </Td>
          </tr>
        ))}
        {rows.length === 0 && (
          <EmptyRow cols={6}>No payslips yet. Compute the run to create them.</EmptyRow>
        )}
      </tbody>
    </Table>
  )
}

export function PayslipDialog({ slip, onClose }: { slip: Payslip; onClose: () => void }) {
  const fmt = useFormat()
  const b = slip.breakdown
  return (
    <Dialog open onClose={onClose} title={`Payslip: ${slip.employee.name}`}>
      <div className="space-y-4 text-sm">
        <p className="text-muted-foreground">
          <Period start={slip.period_start} end={slip.period_end} /> ·{' '}
          {b.employee?.designation ?? ''}{' '}
          {b.employee?.department ? `· ${b.employee.department}` : ''}
        </p>
        <p>
          Paid days {fmt.qty(slip.paid_days)} of {slip.period_days}
          {b.unpaid_leave_days && Number(b.unpaid_leave_days) > 0
            ? ` (${fmt.qty(b.unpaid_leave_days)} unpaid leave)`
            : ''}
        </p>
        <Table>
          <tbody>
            {b.earnings?.map((row) => (
              <tr key={`e-${row.component}`}>
                <Td>{row.component}</Td>
                <Td className="text-right tabular-nums">{fmt.money(row.amount)}</Td>
              </tr>
            ))}
            <tr className="font-medium">
              <Td>Gross pay</Td>
              <Td className="text-right tabular-nums">{fmt.money(slip.gross)}</Td>
            </tr>
            {b.deductions?.map((row) => (
              <tr key={`d-${row.component}`}>
                <Td>Less {row.component}</Td>
                <Td className="text-right tabular-nums">({fmt.money(row.amount)})</Td>
              </tr>
            ))}
            <tr className="border-t-2 border-border font-semibold">
              <Td>Net pay</Td>
              <Td className="text-right tabular-nums">{fmt.money(slip.net)}</Td>
            </tr>
          </tbody>
        </Table>
      </div>
    </Dialog>
  )
}

// ------------------------------------------------------------------ self-service
export function MyHrPage() {
  const me = useMyProfile()
  const hasProfile = !!me.data
  const balances = useMyLeaveBalances(hasProfile)
  const leave = useMyLeaveRequests(hasProfile)
  const payslips = useMyPayslips(hasProfile)
  const team = useLeaveRequests({ status: 'pending' })
  const { can } = useAuth()
  const [applying, setApplying] = useState(false)
  const [slip, setSlip] = useState<Payslip | null>(null)
  if (me.error) {
    const missing = me.error instanceof ApiError && me.error.status === 404
    return missing ? (
      <Alert tone="info">
        You don't have an employee profile in this organization yet. HR can link your login to your
        employee record.
      </Alert>
    ) : (
      <ErrorAlert error={me.error} />
    )
  }
  const e: Employee | undefined = me.data
  if (!e) return null
  const teamRows = (team.data?.results ?? []).filter((r) => r.employee.id !== e.id)
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">{e.full_name}</h2>
          <p className="text-sm text-muted-foreground">
            {e.employee_code} · {e.designation_title ?? 'No designation'} ·{' '}
            {e.department_name ?? 'No department'}
            {e.manager_name && ` · reports to ${e.manager_name}`}
          </p>
        </div>
        <Button onClick={() => setApplying(true)}>Apply for leave</Button>
      </div>
      <section className="space-y-2">
        <h3 className="font-semibold">My leave balance</h3>
        <ErrorAlert error={balances.error} />
        {balances.data && <BalancesTable rows={balances.data} />}
      </section>
      <section className="space-y-2">
        <h3 className="font-semibold">My leave requests</h3>
        <LeaveTable
          rows={leave.data ?? []}
          myEmployeeId={e.id}
          showEmployee={false}
          canDecide={() => false}
        />
      </section>
      {teamRows.length > 0 && (
        <section className="space-y-2">
          <h3 className="font-semibold">Team requests waiting for you</h3>
          <LeaveTable rows={teamRows} myEmployeeId={e.id} canDecide={() => true} />
        </section>
      )}
      <section className="space-y-2">
        <h3 className="font-semibold">My payslips</h3>
        <ErrorAlert error={payslips.error} />
        <PayslipTable rows={payslips.data ?? []} onOpen={setSlip} />
        {!can('hr.view_salary') && (
          <p className="text-xs text-muted-foreground">
            Only payslips from posted payroll runs are shown.
          </p>
        )}
      </section>
      {applying && <LeaveRequestDialog mine onClose={() => setApplying(false)} />}
      {slip && <PayslipDialog slip={slip} onClose={() => setSlip(null)} />}
    </div>
  )
}
