import { useState, type FormEvent, type ReactNode } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import { useMembers } from '@/features/admin/api'
import { useAuth } from '@/features/auth/useAuth'
import { useAccounts, usePaymentMethods } from '@/features/finance/api'
import {
  EMPLOYEE_STATUS,
  EMPLOYMENT_TYPES,
  HR_CHANGED,
  useDepartments,
  useDesignations,
  useEmployees,
  useLeaveTypes,
  useSalaryComponents,
  type Department,
  type Designation,
  type Employee,
  type LeaveType,
  type SalaryComponent,
} from '@/features/hr/api'
import { api } from '@/lib/api'
import { useActionKey } from '@/lib/documents'
import { fieldError, todayIn } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

type Setter = (e: { target: { value: string } }) => void

function FormDialog({
  title,
  error,
  pending,
  submitLabel,
  onClose,
  onSubmit,
  children,
}: {
  title: string
  error: unknown
  pending: boolean
  submitLabel: string
  onClose: () => void
  onSubmit: () => Promise<unknown>
  children: ReactNode
}) {
  async function submit(e: FormEvent) {
    e.preventDefault()
    await onSubmit()
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={title}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={error} />
        {children}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={pending}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

function useForm<T extends Record<string, string>>(initial: T) {
  const [form, setForm] = useState(initial)
  const set =
    (k: keyof T): Setter =>
    (e) =>
      setForm((f) => ({ ...f, [k]: e.target.value }))
  return [form, set] as const
}

const orNull = (v: string) => (v === '' ? null : v)

// ------------------------------------------------------------------ employees
export function EmployeeDialog({
  employee,
  onClose,
}: {
  employee?: Employee
  onClose: () => void
}) {
  const { can, organization } = useAuth()
  const departments = useDepartments()
  const designations = useDesignations()
  const managers = useEmployees({ page_size: 200 })
  const members = useMembers()
  const canLinkUser = can('admin.view_members')
  const [form, set] = useForm({
    first_name: employee?.first_name ?? '',
    last_name: employee?.last_name ?? '',
    work_email: employee?.work_email ?? '',
    phone: employee?.phone ?? '',
    department: employee?.department ?? '',
    designation: employee?.designation ?? '',
    manager: employee?.manager ?? '',
    user: employee?.user ?? '',
    employment_type: employee?.employment_type ?? 'full_time',
    status: employee?.status ?? 'active',
    date_of_joining: employee?.date_of_joining ?? todayIn(organization?.timezone),
  })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      employee ? api.put(`hr/employees/${employee.id}/`, body) : api.post('hr/employees/', body),
    HR_CHANGED,
  )
  const err = (k: string) => fieldError(save.error, k)
  const body = {
    ...form,
    employee_code: employee?.employee_code ?? '',
    department: orNull(form.department),
    designation: orNull(form.designation),
    manager: orNull(form.manager),
    ...(canLinkUser ? { user: orNull(form.user) } : {}),
  }
  return (
    <FormDialog
      title={employee ? `Edit ${employee.full_name}` : 'New employee'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save employee"
      onClose={onClose}
      onSubmit={() => save.mutateAsync(body)}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="First name" htmlFor="emp-first" error={err('first_name')}>
          <Input id="emp-first" required value={form.first_name} onChange={set('first_name')} />
        </Field>
        <Field label="Last name" htmlFor="emp-last" error={err('last_name')}>
          <Input id="emp-last" value={form.last_name} onChange={set('last_name')} />
        </Field>
        <Field label="Work email" htmlFor="emp-email" error={err('work_email')}>
          <Input id="emp-email" type="email" value={form.work_email} onChange={set('work_email')} />
        </Field>
        <Field label="Phone" htmlFor="emp-phone">
          <Input id="emp-phone" value={form.phone} onChange={set('phone')} />
        </Field>
        <Field label="Department" htmlFor="emp-dept" error={err('department')}>
          <Select id="emp-dept" value={form.department} onChange={set('department')}>
            <option value="">None</option>
            {departments.data?.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Designation" htmlFor="emp-desig" error={err('designation')}>
          <Select id="emp-desig" value={form.designation} onChange={set('designation')}>
            <option value="">None</option>
            {designations.data?.map((d) => (
              <option key={d.id} value={d.id}>
                {d.title}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Manager" htmlFor="emp-manager" error={err('manager')}>
          <Select id="emp-manager" value={form.manager} onChange={set('manager')}>
            <option value="">None</option>
            {managers.data?.results
              .filter((m) => m.id !== employee?.id)
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.full_name}
                </option>
              ))}
          </Select>
        </Field>
        <Field label="Employment type" htmlFor="emp-type">
          <Select id="emp-type" value={form.employment_type} onChange={set('employment_type')}>
            {EMPLOYMENT_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Date of joining" htmlFor="emp-join" error={err('date_of_joining')}>
          <Input
            id="emp-join"
            type="date"
            required
            value={form.date_of_joining}
            onChange={set('date_of_joining')}
          />
        </Field>
        <Field label="Status" htmlFor="emp-status" error={err('status')}>
          <Select id="emp-status" value={form.status} onChange={set('status')}>
            {Object.entries(EMPLOYEE_STATUS)
              .filter(([v]) => v !== 'exited')
              .map(([v, label]) => (
                <option key={v} value={v}>
                  {label}
                </option>
              ))}
          </Select>
        </Field>
        {canLinkUser && (
          <Field label="Login (self-service)" htmlFor="emp-user" error={err('user')}>
            <Select id="emp-user" value={form.user} onChange={set('user')}>
              <option value="">No login</option>
              {members.data?.results
                .filter((m) => m.status === 'active')
                .map((m) => (
                  <option key={m.user.id} value={m.user.id}>
                    {m.user.full_name || m.user.email}
                  </option>
                ))}
            </Select>
          </Field>
        )}
      </div>
    </FormDialog>
  )
}

export function OffboardDialog({ employee, onClose }: { employee: Employee; onClose: () => void }) {
  const { organization } = useAuth()
  const [key] = useActionKey()
  const [form, set] = useForm({ exit_date: todayIn(organization?.timezone) })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      api.post(`hr/employees/${employee.id}/offboard/`, body, { idempotencyKey: key }),
    HR_CHANGED,
  )
  return (
    <FormDialog
      title={`Offboard ${employee.full_name}`}
      error={save.error}
      pending={save.isPending}
      submitLabel="Offboard"
      onClose={onClose}
      onSubmit={() => save.mutateAsync(form)}
    >
      <p className="text-sm text-muted-foreground">
        Their future leave is cancelled and they stop appearing in new payroll runs after this date.
      </p>
      <Field
        label="Last working day"
        htmlFor="exit-date"
        error={fieldError(save.error, 'exit_date')}
      >
        <Input
          id="exit-date"
          type="date"
          required
          value={form.exit_date}
          onChange={set('exit_date')}
        />
      </Field>
    </FormDialog>
  )
}

// ------------------------------------------------------------------ org structure
export function DepartmentDialog({
  department,
  onClose,
}: {
  department?: Department
  onClose: () => void
}) {
  const employees = useEmployees({ page_size: 200 })
  const [form, set] = useForm({
    name: department?.name ?? '',
    manager: department?.manager ?? '',
  })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      department
        ? api.put(`hr/departments/${department.id}/`, body)
        : api.post('hr/departments/', body),
    HR_CHANGED,
  )
  return (
    <FormDialog
      title={department ? `Edit ${department.name}` : 'New department'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save department"
      onClose={onClose}
      onSubmit={() => save.mutateAsync({ ...form, manager: orNull(form.manager) })}
    >
      <Field label="Name" htmlFor="dept-name" error={fieldError(save.error, 'name')}>
        <Input id="dept-name" required value={form.name} onChange={set('name')} />
      </Field>
      <Field label="Head of department" htmlFor="dept-manager">
        <Select id="dept-manager" value={form.manager} onChange={set('manager')}>
          <option value="">None</option>
          {employees.data?.results.map((e) => (
            <option key={e.id} value={e.id}>
              {e.full_name}
            </option>
          ))}
        </Select>
      </Field>
    </FormDialog>
  )
}

export function DesignationDialog({
  designation,
  onClose,
}: {
  designation?: Designation
  onClose: () => void
}) {
  const [form, set] = useForm({ title: designation?.title ?? '' })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      designation
        ? api.put(`hr/designations/${designation.id}/`, body)
        : api.post('hr/designations/', body),
    HR_CHANGED,
  )
  return (
    <FormDialog
      title={designation ? `Edit ${designation.title}` : 'New designation'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save designation"
      onClose={onClose}
      onSubmit={() => save.mutateAsync(form)}
    >
      <Field label="Title" htmlFor="desig-title" error={fieldError(save.error, 'title')}>
        <Input id="desig-title" required value={form.title} onChange={set('title')} />
      </Field>
    </FormDialog>
  )
}

// ------------------------------------------------------------------ leave
export function LeaveTypeDialog({
  leaveType,
  onClose,
}: {
  leaveType?: LeaveType
  onClose: () => void
}) {
  const [form, set] = useForm({
    name: leaveType?.name ?? '',
    annual_allocation: leaveType ? String(Number(leaveType.annual_allocation)) : '0',
    is_paid: leaveType ? String(leaveType.is_paid) : 'true',
    is_active: leaveType ? String(leaveType.is_active) : 'true',
  })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      leaveType
        ? api.put(`hr/leave-types/${leaveType.id}/`, body)
        : api.post('hr/leave-types/', body),
    HR_CHANGED,
  )
  const err = (k: string) => fieldError(save.error, k)
  return (
    <FormDialog
      title={leaveType ? `Edit ${leaveType.name}` : 'New leave type'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save leave type"
      onClose={onClose}
      onSubmit={() =>
        save.mutateAsync({
          ...form,
          is_paid: form.is_paid === 'true',
          is_active: form.is_active === 'true',
        })
      }
    >
      <Field label="Name" htmlFor="lt-name" error={err('name')}>
        <Input id="lt-name" required value={form.name} onChange={set('name')} />
      </Field>
      <Field
        label="Days per year (0 = no limit)"
        htmlFor="lt-alloc"
        error={err('annual_allocation')}
      >
        <Input
          id="lt-alloc"
          inputMode="decimal"
          value={form.annual_allocation}
          onChange={set('annual_allocation')}
        />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Paid" htmlFor="lt-paid">
          <Select id="lt-paid" value={form.is_paid} onChange={set('is_paid')}>
            <option value="true">Paid leave</option>
            <option value="false">Unpaid (reduces salary)</option>
          </Select>
        </Field>
        <Field label="Status" htmlFor="lt-active">
          <Select id="lt-active" value={form.is_active} onChange={set('is_active')}>
            <option value="true">Active</option>
            <option value="false">Inactive</option>
          </Select>
        </Field>
      </div>
    </FormDialog>
  )
}

/** Apply for leave: for yourself (self-service) or, with HR rights, for someone else. */
export function LeaveRequestDialog({ mine, onClose }: { mine: boolean; onClose: () => void }) {
  const { organization } = useAuth()
  const today = todayIn(organization?.timezone)
  const types = useLeaveTypes()
  const employees = useEmployees({ page_size: 200 }, !mine)
  const [form, set] = useForm({
    employee: '',
    leave_type: '',
    start_date: today,
    end_date: today,
    days: '',
    reason: '',
  })
  const save = useInvalidatingMutation(
    (body: unknown) => api.post(mine ? 'hr/me/leave-requests/' : 'hr/leave-requests/', body),
    HR_CHANGED,
  )
  const err = (k: string) => fieldError(save.error, k)
  const body = {
    leave_type: form.leave_type,
    start_date: form.start_date,
    end_date: form.end_date,
    days: orNull(form.days),
    reason: form.reason,
    ...(mine ? {} : { employee: orNull(form.employee) }),
  }
  return (
    <FormDialog
      title={mine ? 'Apply for leave' : 'Record leave'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Submit request"
      onClose={onClose}
      onSubmit={() => save.mutateAsync(body)}
    >
      {!mine && (
        <Field label="Employee" htmlFor="lr-emp" error={err('employee')}>
          <Select id="lr-emp" required value={form.employee} onChange={set('employee')}>
            <option value="">Choose an employee</option>
            {employees.data?.results.map((e) => (
              <option key={e.id} value={e.id}>
                {e.full_name}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field label="Leave type" htmlFor="lr-type" error={err('leave_type')}>
        <Select id="lr-type" required value={form.leave_type} onChange={set('leave_type')}>
          <option value="">Choose a type</option>
          {types.data
            ?.filter((t) => t.is_active)
            .map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
        </Select>
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="From" htmlFor="lr-start" error={err('start_date')}>
          <Input
            id="lr-start"
            type="date"
            required
            value={form.start_date}
            onChange={set('start_date')}
          />
        </Field>
        <Field label="To" htmlFor="lr-end" error={err('end_date')}>
          <Input
            id="lr-end"
            type="date"
            required
            value={form.end_date}
            onChange={set('end_date')}
          />
        </Field>
      </div>
      <Field
        label="Days (leave empty to count calendar days, or 0.5 for half a day)"
        htmlFor="lr-days"
        error={err('days')}
      >
        <Input id="lr-days" inputMode="decimal" value={form.days} onChange={set('days')} />
      </Field>
      <Field label="Reason" htmlFor="lr-reason" error={err('reason')}>
        <Input id="lr-reason" value={form.reason} onChange={set('reason')} />
      </Field>
    </FormDialog>
  )
}

/** A short comment before a decision (required when rejecting). */
export function CommentDialog({
  title,
  label,
  required,
  submitLabel,
  error,
  pending,
  onSubmit,
  onClose,
}: {
  title: string
  label: string
  required: boolean
  submitLabel: string
  error: unknown
  pending: boolean
  onSubmit: (comment: string) => Promise<unknown>
  onClose: () => void
}) {
  const [comment, setComment] = useState('')
  return (
    <FormDialog
      title={title}
      error={error}
      pending={pending}
      submitLabel={submitLabel}
      onClose={onClose}
      onSubmit={() => onSubmit(comment)}
    >
      <Field label={label} htmlFor="decision-comment" error={fieldError(error, 'comment')}>
        <Input
          id="decision-comment"
          required={required}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
      </Field>
    </FormDialog>
  )
}

// ------------------------------------------------------------------ payroll setup
export function ComponentDialog({
  component,
  onClose,
}: {
  component?: SalaryComponent
  onClose: () => void
}) {
  const accounts = useAccounts()
  const [form, set] = useForm({
    name: component?.name ?? '',
    component_type: component?.component_type ?? 'earning',
    calc_type: component?.calc_type ?? 'fixed',
    liability_account: component?.liability_account ?? '',
    is_active: component ? String(component.is_active) : 'true',
  })
  const save = useInvalidatingMutation(
    (body: unknown) =>
      component
        ? api.put(`hr/salary-components/${component.id}/`, body)
        : api.post('hr/salary-components/', body),
    HR_CHANGED,
  )
  const err = (k: string) => fieldError(save.error, k)
  const liabilities = accounts.data?.filter((a) => a.account_type === 'liability' && a.is_postable)
  return (
    <FormDialog
      title={component ? `Edit ${component.name}` : 'New salary component'}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save component"
      onClose={onClose}
      onSubmit={() =>
        save.mutateAsync({
          ...form,
          liability_account:
            form.component_type === 'deduction' ? orNull(form.liability_account) : null,
          is_active: form.is_active === 'true',
        })
      }
    >
      <Field label="Name" htmlFor="sc-name" error={err('name')}>
        <Input id="sc-name" required value={form.name} onChange={set('name')} />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Type" htmlFor="sc-type" error={err('component_type')}>
          <Select id="sc-type" value={form.component_type} onChange={set('component_type')}>
            <option value="earning">Earning (allowance)</option>
            <option value="deduction">Deduction</option>
          </Select>
        </Field>
        <Field label="Calculated as" htmlFor="sc-calc" error={err('calc_type')}>
          <Select id="sc-calc" value={form.calc_type} onChange={set('calc_type')}>
            <option value="fixed">Fixed amount per month</option>
            <option value="percent_of_basic">Percent of basic</option>
          </Select>
        </Field>
      </div>
      {form.component_type === 'deduction' && (
        <Field
          label="Owed to (liability account)"
          htmlFor="sc-liab"
          error={err('liability_account')}
        >
          <Select id="sc-liab" value={form.liability_account} onChange={set('liability_account')}>
            <option value="">Default deductions payable</option>
            {liabilities?.map((a) => (
              <option key={a.id} value={a.id}>
                {a.code} {a.name}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field label="Status" htmlFor="sc-active">
        <Select id="sc-active" value={form.is_active} onChange={set('is_active')}>
          <option value="true">Active</option>
          <option value="false">Inactive</option>
        </Select>
      </Field>
    </FormDialog>
  )
}

export function SalaryStructureDialog({
  employee,
  onClose,
}: {
  employee: Employee
  onClose: () => void
}) {
  const { organization } = useAuth()
  const components = useSalaryComponents()
  const [effective, setEffective] = useState(todayIn(organization?.timezone))
  const [basic, setBasic] = useState('')
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const save = useInvalidatingMutation(
    (body: unknown) => api.post(`hr/employees/${employee.id}/salary-structures/`, body),
    HR_CHANGED,
  )
  const lines = Object.entries(amounts)
    .filter(([, v]) => v.trim() !== '')
    .map(([component, amount_or_percent]) => ({ component, amount_or_percent }))
  return (
    <FormDialog
      title={`New salary for ${employee.full_name}`}
      error={save.error}
      pending={save.isPending}
      submitLabel="Save salary"
      onClose={onClose}
      onSubmit={() => save.mutateAsync({ effective_from: effective, basic_monthly: basic, lines })}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Effective from"
          htmlFor="ss-from"
          error={fieldError(save.error, 'effective_from')}
        >
          <Input
            id="ss-from"
            type="date"
            required
            value={effective}
            onChange={(e) => setEffective(e.target.value)}
          />
        </Field>
        <Field
          label="Basic salary per month"
          htmlFor="ss-basic"
          error={fieldError(save.error, 'basic_monthly')}
        >
          <Input
            id="ss-basic"
            inputMode="decimal"
            required
            value={basic}
            onChange={(e) => setBasic(e.target.value)}
          />
        </Field>
      </div>
      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">Components (leave empty to skip)</legend>
        {components.data
          ?.filter((c) => c.is_active)
          .map((c) => (
            <Field
              key={c.id}
              label={`${c.name} (${c.component_type}, ${
                c.calc_type === 'fixed' ? 'amount' : '% of basic'
              })`}
              htmlFor={`ss-${c.id}`}
            >
              <Input
                id={`ss-${c.id}`}
                inputMode="decimal"
                value={amounts[c.id] ?? ''}
                onChange={(e) => setAmounts({ ...amounts, [c.id]: e.target.value })}
              />
            </Field>
          ))}
      </fieldset>
    </FormDialog>
  )
}

/** Default period for a new run: the previous calendar month. */
function previousMonth(today: string): { start: string; end: string } {
  const [y, m] = today.split('-').map(Number)
  const year = m === 1 ? y - 1 : y
  const month = m === 1 ? 12 : m - 1
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate()
  const mm = String(month).padStart(2, '0')
  return { start: `${year}-${mm}-01`, end: `${year}-${mm}-${last}` }
}

export function PayrollRunDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (id: string) => void
}) {
  const { organization } = useAuth()
  const p = previousMonth(todayIn(organization?.timezone))
  const [form, set] = useForm({ period_start: p.start, period_end: p.end })
  const save = useInvalidatingMutation(
    (body: unknown) => api.post<{ id: string }>('hr/payroll-runs/', body),
    HR_CHANGED,
  )
  return (
    <FormDialog
      title="New payroll run"
      error={save.error}
      pending={save.isPending}
      submitLabel="Create run"
      onClose={onClose}
      onSubmit={async () => onCreated((await save.mutateAsync(form)).id)}
    >
      <p className="text-sm text-muted-foreground">
        A run covers one calendar month, or part of one.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="From" htmlFor="pr-start" error={fieldError(save.error, 'period_start')}>
          <Input
            id="pr-start"
            type="date"
            required
            value={form.period_start}
            onChange={set('period_start')}
          />
        </Field>
        <Field label="To" htmlFor="pr-end" error={fieldError(save.error, 'period_end')}>
          <Input
            id="pr-end"
            type="date"
            required
            value={form.period_end}
            onChange={set('period_end')}
          />
        </Field>
      </div>
    </FormDialog>
  )
}

export function PayrollPayDialog({ runId, onClose }: { runId: string; onClose: () => void }) {
  const { organization } = useAuth()
  const methods = usePaymentMethods()
  const [key] = useActionKey()
  const [form, set] = useForm({ payment_method: '', payment_date: todayIn(organization?.timezone) })
  const pay = useInvalidatingMutation(
    (body: unknown) => api.post(`hr/payroll-runs/${runId}/pay/`, body, { idempotencyKey: key }),
    HR_CHANGED,
  )
  return (
    <FormDialog
      title="Pay salaries"
      error={pay.error}
      pending={pay.isPending}
      submitLabel="Record salary payment"
      onClose={onClose}
      onSubmit={() => pay.mutateAsync(form)}
    >
      <p className="text-sm text-muted-foreground">
        Records one payment of the total net pay, clearing salaries payable.
      </p>
      <Field label="Paid from" htmlFor="pay-method" error={fieldError(pay.error, 'payment_method')}>
        <Select
          id="pay-method"
          required
          value={form.payment_method}
          onChange={set('payment_method')}
        >
          <option value="">Choose a payment method</option>
          {methods.data
            ?.filter((m) => m.is_active)
            .map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
        </Select>
      </Field>
      <Field label="Payment date" htmlFor="pay-date" error={fieldError(pay.error, 'payment_date')}>
        <Input
          id="pay-date"
          type="date"
          required
          value={form.payment_date}
          onChange={set('payment_date')}
        />
      </Field>
    </FormDialog>
  )
}
