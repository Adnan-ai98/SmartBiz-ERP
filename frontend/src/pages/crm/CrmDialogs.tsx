import { useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/input'
import {
  ACTIVITY_TYPES,
  OPEN_STAGES,
  crmKeys,
  useCustomers,
  type Activity,
  type Customer,
  type Lead,
  type Opportunity,
} from '@/features/crm/api'
import { api } from '@/lib/api'
import { fieldError } from '@/lib/errors'
import { keepOpenOnError, useInvalidatingMutation } from '@/lib/mutation'

const textarea = 'min-h-16 w-full rounded-md border border-border bg-card px-3 py-2 text-sm'

function Actions({
  onClose,
  busy,
  label = 'Save',
}: {
  onClose: () => void
  busy: boolean
  label?: string
}) {
  return (
    <div className="flex justify-end gap-2">
      <Button variant="ghost" onClick={onClose}>
        Cancel
      </Button>
      <Button type="submit" disabled={busy}>
        {label}
      </Button>
    </div>
  )
}

export function CustomerDialog({
  customer,
  onClose,
  onSaved,
}: {
  customer?: Customer
  onClose: () => void
  onSaved?: (c: Customer) => void
}) {
  const [f, setF] = useState({
    name: customer?.name ?? '',
    customer_type: customer?.customer_type ?? 'company',
    code: customer?.code ?? '',
    email: customer?.email ?? '',
    phone: customer?.phone ?? '',
    tax_id: customer?.tax_id ?? '',
    billing_address: customer?.billing_address ?? '',
    payment_terms_days: String(customer?.payment_terms_days ?? 0),
    credit_limit: customer?.credit_limit ?? '0',
    notes: customer?.notes ?? '',
  })
  const save = useInvalidatingMutation(
    (body: typeof f) =>
      customer
        ? api.patch<Customer>(`crm/customers/${customer.id}/`, body)
        : api.post<Customer>('crm/customers/', body),
    [crmKeys.all],
  )
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF({ ...f, [k]: e.target.value })
  const err = (k: string) => fieldError(save.error, k)
  async function submit(e: FormEvent) {
    e.preventDefault()
    const c = await save.mutateAsync(f)
    onSaved?.(c)
    onClose()
  }
  return (
    <Dialog open onClose={onClose} title={customer ? `Edit ${customer.name}` : 'New customer'}>
      <form onSubmit={keepOpenOnError(submit)} className="space-y-4">
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" htmlFor="c-name" error={err('name')}>
            <Input id="c-name" required value={f.name} onChange={set('name')} />
          </Field>
          <Field label="Type" htmlFor="c-type">
            <Select id="c-type" value={f.customer_type} onChange={set('customer_type')}>
              <option value="company">Company</option>
              <option value="individual">Individual</option>
            </Select>
          </Field>
          <Field
            label="Code"
            htmlFor="c-code"
            error={err('code')}
            hint="Leave empty to number automatically."
          >
            <Input id="c-code" value={f.code} onChange={set('code')} />
          </Field>
          <Field label="Tax ID" htmlFor="c-tax">
            <Input id="c-tax" value={f.tax_id} onChange={set('tax_id')} />
          </Field>
          <Field label="Email" htmlFor="c-email" error={err('email')}>
            <Input id="c-email" type="email" value={f.email} onChange={set('email')} />
          </Field>
          <Field label="Phone" htmlFor="c-phone">
            <Input id="c-phone" value={f.phone} onChange={set('phone')} />
          </Field>
          <Field label="Payment terms (days)" htmlFor="c-terms" error={err('payment_terms_days')}>
            <Input
              id="c-terms"
              inputMode="numeric"
              value={f.payment_terms_days}
              onChange={set('payment_terms_days')}
            />
          </Field>
          <Field label="Credit limit" htmlFor="c-credit" error={err('credit_limit')}>
            <Input
              id="c-credit"
              inputMode="decimal"
              value={f.credit_limit}
              onChange={set('credit_limit')}
            />
          </Field>
        </div>
        <Field label="Billing address" htmlFor="c-addr">
          <textarea
            id="c-addr"
            className={textarea}
            value={f.billing_address}
            onChange={set('billing_address')}
          />
        </Field>
        <Actions onClose={onClose} busy={save.isPending} />
      </form>
    </Dialog>
  )
}

export function ContactDialog({
  customerId,
  onClose,
}: {
  customerId: string
  onClose: () => void
}) {
  const [f, setF] = useState({
    first_name: '',
    last_name: '',
    email: '',
    phone: '',
    job_title: '',
    is_primary: false,
  })
  const save = useInvalidatingMutation(
    (body: typeof f) => api.post('crm/contacts/', { ...body, customer: customerId }),
    [crmKeys.all],
  )
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF({ ...f, [k]: e.target.value })
  return (
    <Dialog open onClose={onClose} title="New contact">
      <form
        className="space-y-4"
        onSubmit={keepOpenOnError(async (e) => {
          e.preventDefault()
          await save.mutateAsync(f)
          onClose()
        })}
      >
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="First name" htmlFor="ct-first">
            <Input id="ct-first" required value={f.first_name} onChange={set('first_name')} />
          </Field>
          <Field label="Last name" htmlFor="ct-last">
            <Input id="ct-last" value={f.last_name} onChange={set('last_name')} />
          </Field>
          <Field label="Email" htmlFor="ct-email" error={fieldError(save.error, 'email')}>
            <Input id="ct-email" type="email" value={f.email} onChange={set('email')} />
          </Field>
          <Field label="Phone" htmlFor="ct-phone">
            <Input id="ct-phone" value={f.phone} onChange={set('phone')} />
          </Field>
          <Field label="Job title" htmlFor="ct-job">
            <Input id="ct-job" value={f.job_title} onChange={set('job_title')} />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={f.is_primary}
            onChange={(e) => setF({ ...f, is_primary: e.target.checked })}
          />
          Primary contact
        </label>
        <Actions onClose={onClose} busy={save.isPending} />
      </form>
    </Dialog>
  )
}

export function LeadDialog({ lead, onClose }: { lead?: Lead; onClose: () => void }) {
  const [f, setF] = useState({
    title: lead?.title ?? '',
    company_name: lead?.company_name ?? '',
    contact_name: lead?.contact_name ?? '',
    email: lead?.email ?? '',
    phone: lead?.phone ?? '',
    source: lead?.source ?? '',
    estimated_value: lead?.estimated_value ?? '0',
    notes: lead?.notes ?? '',
  })
  const save = useInvalidatingMutation(
    (body: typeof f) =>
      lead ? api.patch(`crm/leads/${lead.id}/`, body) : api.post('crm/leads/', body),
    [crmKeys.all],
  )
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF({ ...f, [k]: e.target.value })
  return (
    <Dialog open onClose={onClose} title={lead ? 'Edit lead' : 'New lead'}>
      <form
        className="space-y-4"
        onSubmit={keepOpenOnError(async (e) => {
          e.preventDefault()
          await save.mutateAsync(f)
          onClose()
        })}
      >
        <ErrorAlert error={save.error} />
        <Field
          label="What is the opportunity?"
          htmlFor="l-title"
          error={fieldError(save.error, 'title')}
        >
          <Input id="l-title" required value={f.title} onChange={set('title')} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Company" htmlFor="l-co">
            <Input id="l-co" value={f.company_name} onChange={set('company_name')} />
          </Field>
          <Field label="Contact person" htmlFor="l-contact">
            <Input id="l-contact" value={f.contact_name} onChange={set('contact_name')} />
          </Field>
          <Field label="Email" htmlFor="l-email" error={fieldError(save.error, 'email')}>
            <Input id="l-email" type="email" value={f.email} onChange={set('email')} />
          </Field>
          <Field label="Phone" htmlFor="l-phone">
            <Input id="l-phone" value={f.phone} onChange={set('phone')} />
          </Field>
          <Field label="Source" htmlFor="l-src" hint="Website, referral, exhibition…">
            <Input id="l-src" value={f.source} onChange={set('source')} />
          </Field>
          <Field
            label="Estimated value"
            htmlFor="l-val"
            error={fieldError(save.error, 'estimated_value')}
          >
            <Input
              id="l-val"
              inputMode="decimal"
              value={f.estimated_value}
              onChange={set('estimated_value')}
            />
          </Field>
        </div>
        <Field label="Notes" htmlFor="l-notes">
          <textarea id="l-notes" className={textarea} value={f.notes} onChange={set('notes')} />
        </Field>
        <Actions onClose={onClose} busy={save.isPending} />
      </form>
    </Dialog>
  )
}

export function OpportunityDialog({
  opportunity,
  customerId,
  onClose,
}: {
  opportunity?: Opportunity
  customerId?: string
  onClose: () => void
}) {
  const customers = useCustomers({ page_size: 100 }, !customerId && !opportunity)
  const [f, setF] = useState({
    name: opportunity?.name ?? '',
    customer: opportunity?.customer ?? customerId ?? '',
    stage: opportunity?.stage ?? 'prospecting',
    expected_value: opportunity?.expected_value ?? '0',
    probability: String(opportunity?.probability ?? 10),
    expected_close_date: opportunity?.expected_close_date ?? '',
  })
  const customer = f.customer || customers.data?.results[0]?.id || ''
  const save = useInvalidatingMutation(
    (body: typeof f) => {
      const payload = { ...body, customer, expected_close_date: body.expected_close_date || null }
      return opportunity
        ? api.patch(`crm/opportunities/${opportunity.id}/`, payload)
        : api.post('crm/opportunities/', payload)
    },
    [crmKeys.all],
  )
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) =>
    setF({ ...f, [k]: e.target.value })
  const err = (k: string) => fieldError(save.error, k)
  return (
    <Dialog open onClose={onClose} title={opportunity ? 'Edit opportunity' : 'New opportunity'}>
      <form
        className="space-y-4"
        onSubmit={keepOpenOnError(async (e) => {
          e.preventDefault()
          await save.mutateAsync(f)
          onClose()
        })}
      >
        <ErrorAlert error={save.error} />
        <Field label="Name" htmlFor="o-name" error={err('name')}>
          <Input id="o-name" required value={f.name} onChange={set('name')} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          {!customerId && !opportunity && (
            <Field label="Customer" htmlFor="o-cust" error={err('customer')}>
              <Select id="o-cust" value={customer} onChange={set('customer')}>
                {customers.data?.results.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.code} · {c.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Stage" htmlFor="o-stage">
            <Select id="o-stage" value={f.stage} onChange={set('stage')}>
              {OPEN_STAGES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Expected value" htmlFor="o-val" error={err('expected_value')}>
            <Input
              id="o-val"
              inputMode="decimal"
              value={f.expected_value}
              onChange={set('expected_value')}
            />
          </Field>
          <Field label="Probability (%)" htmlFor="o-prob" error={err('probability')}>
            <Input
              id="o-prob"
              inputMode="numeric"
              value={f.probability}
              onChange={set('probability')}
            />
          </Field>
          <Field label="Expected close" htmlFor="o-close">
            <Input
              id="o-close"
              type="date"
              value={f.expected_close_date}
              onChange={set('expected_close_date')}
            />
          </Field>
        </div>
        <Actions onClose={onClose} busy={save.isPending} />
      </form>
    </Dialog>
  )
}

export function ActivityDialog({
  related,
  onClose,
}: {
  related: { type: Activity['related_type']; id: string; label: string }
  onClose: () => void
}) {
  const [f, setF] = useState({
    activity_type: 'call',
    subject: '',
    body: '',
    due_at: '',
    is_done: true,
  })
  const save = useInvalidatingMutation(
    (body: typeof f) =>
      api.post('crm/activities/', {
        ...body,
        due_at: body.due_at ? new Date(body.due_at).toISOString() : null,
        related_type: related.type,
        related_id: related.id,
      }),
    [crmKeys.all],
  )
  return (
    <Dialog open onClose={onClose} title={`Log activity · ${related.label}`}>
      <form
        className="space-y-4"
        onSubmit={keepOpenOnError(async (e) => {
          e.preventDefault()
          await save.mutateAsync(f)
          onClose()
        })}
      >
        <ErrorAlert error={save.error} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Type" htmlFor="a-type">
            <Select
              id="a-type"
              value={f.activity_type}
              onChange={(e) => setF({ ...f, activity_type: e.target.value })}
            >
              {ACTIVITY_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="Due"
            htmlFor="a-due"
            hint="For follow-ups. Leave empty for something already done."
          >
            <Input
              id="a-due"
              type="datetime-local"
              value={f.due_at}
              onChange={(e) => setF({ ...f, due_at: e.target.value, is_done: !e.target.value })}
            />
          </Field>
        </div>
        <Field label="Subject" htmlFor="a-subj" error={fieldError(save.error, 'subject')}>
          <Input
            id="a-subj"
            required
            value={f.subject}
            onChange={(e) => setF({ ...f, subject: e.target.value })}
          />
        </Field>
        <Field label="Notes" htmlFor="a-body">
          <textarea
            id="a-body"
            className={textarea}
            value={f.body}
            onChange={(e) => setF({ ...f, body: e.target.value })}
          />
        </Field>
        <Actions onClose={onClose} busy={save.isPending} label="Log activity" />
      </form>
    </Dialog>
  )
}
