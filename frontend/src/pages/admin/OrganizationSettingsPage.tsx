import { useMemo, useState, type FormEvent } from 'react'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { adminKeys, useAdminMutation, useOrganization } from '@/features/admin/api'
import type { Organization } from '@/features/auth/types'
import { useAuth } from '@/features/auth/useAuth'
import { keepOpenOnError } from '@/lib/mutation'
import { api, ApiError } from '@/lib/api'
import { formatDate, formatMoney } from '@/lib/format'
import { currencyOptions, MONTHS, timezoneOptions } from '@/lib/intl'

type Form = Omit<Organization, 'id' | 'slug' | 'status' | 'created_at' | 'document_prefixes'>

const TEXT_FIELDS: [keyof Form, string][] = [
  ['name', 'Display name'],
  ['legal_name', 'Legal name'],
  ['tax_id', 'Tax ID'],
  ['email', 'Email'],
  ['phone', 'Phone'],
  ['address_line1', 'Address line 1'],
  ['address_line2', 'Address line 2'],
  ['city', 'City'],
  ['region', 'State / region'],
  ['postal_code', 'Postal code'],
  ['country', 'Country (ISO code, e.g. PK)'],
]

export function OrganizationSettingsPage() {
  const org = useOrganization()
  if (org.error) return <ErrorAlert error={org.error} />
  if (!org.data) return <p className="text-sm text-muted-foreground">Loading…</p>
  // Keyed so the form resets if the organization data is reloaded.
  return <OrganizationForm key={org.data.id} initial={org.data} />
}

function OrganizationForm({ initial }: { initial: Organization }) {
  const { can, reload } = useAuth()
  const editable = can('admin.manage_organization')
  const [form, setForm] = useState<Form>(initial)
  const [saved, setSaved] = useState(false)
  const currencies = useMemo(() => currencyOptions(), [])
  const zones = useMemo(() => timezoneOptions(), [])
  const save = useAdminMutation(
    (body: Partial<Form>) => api.patch<Organization>('organization/', body),
    [adminKeys.org],
  )

  const fe = save.error instanceof ApiError ? save.error.fieldErrors : {}
  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setSaved(false)
    setForm({ ...form, [k]: v })
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    await save.mutateAsync(form)
    await reload() // org name/currency shown in the shell
    setSaved(true)
  }

  return (
    <form onSubmit={keepOpenOnError(submit)} className="grid gap-5 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle>Company details</CardTitle>
          <CardDescription>
            Shown on documents such as invoices and purchase orders.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          {TEXT_FIELDS.map(([k, label]) => (
            <Field key={k} label={label} htmlFor={k} error={fe[k]?.join(' ')}>
              <Input
                id={k}
                value={String(form[k] ?? '')}
                disabled={!editable}
                onChange={(e) => set(k, e.target.value as never)}
              />
            </Field>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Localisation</CardTitle>
          <CardDescription>Nothing is assumed: every organization chooses its own.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <Field
            label="Base currency"
            htmlFor="base_currency"
            error={fe.base_currency?.join(' ')}
            hint="Locked once the ledger has postings (from Phase 3)."
          >
            <Select
              id="base_currency"
              value={form.base_currency}
              disabled={!editable}
              onChange={(e) => set('base_currency', e.target.value)}
            >
              {currencies.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
          <Field label="Timezone" htmlFor="timezone" error={fe.timezone?.join(' ')}>
            <Select
              id="timezone"
              value={form.timezone}
              disabled={!editable}
              onChange={(e) => set('timezone', e.target.value)}
            >
              {zones.map((z) => (
                <option key={z}>{z}</option>
              ))}
            </Select>
          </Field>
          <Field
            label="Locale"
            htmlFor="locale"
            error={fe.locale?.join(' ')}
            hint="Controls number and date formats."
          >
            <Input
              id="locale"
              value={form.locale}
              disabled={!editable}
              onChange={(e) => set('locale', e.target.value)}
            />
          </Field>
          <Field
            label="Fiscal year starts"
            htmlFor="fy"
            error={fe.fiscal_year_start_month?.join(' ')}
          >
            <Select
              id="fy"
              value={form.fiscal_year_start_month}
              disabled={!editable}
              onChange={(e) => set('fiscal_year_start_month', Number(e.target.value))}
            >
              {MONTHS.map((m, i) => (
                <option key={m} value={i + 1}>
                  {m}
                </option>
              ))}
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={form.allow_negative_stock}
              disabled={!editable}
              onChange={(e) => set('allow_negative_stock', e.target.checked)}
            />
            Allow negative stock
          </label>
          <Field
            label="Price variance tolerance (%)"
            htmlFor="variance-tolerance"
            hint="Supplier bills whose unit cost differs from the goods receipt by more than this need a manager's approval before posting."
            error={fe.price_variance_tolerance_percent?.join(' ')}
          >
            <Input
              id="variance-tolerance"
              type="number"
              min="0"
              max="100"
              step="0.01"
              required
              value={form.price_variance_tolerance_percent}
              disabled={!editable}
              onChange={(e) => set('price_variance_tolerance_percent', e.target.value)}
            />
          </Field>
          <div className="rounded-md bg-muted p-3 text-xs text-muted-foreground">
            Preview: {formatMoney('1234567.5', form.base_currency, form.locale)} ·{' '}
            {formatDate('2026-07-01', form.locale)}
          </div>
        </CardContent>
      </Card>
      {editable && (
        <div className="flex items-center gap-3 lg:col-span-3">
          <Button type="submit" disabled={save.isPending}>
            {save.isPending ? 'Saving…' : 'Save changes'}
          </Button>
          {saved && (
            <Alert tone="success" className="py-1">
              Saved.
            </Alert>
          )}
          {save.error && !Object.keys(fe).length ? <ErrorAlert error={save.error} /> : null}
        </div>
      )}
    </form>
  )
}
