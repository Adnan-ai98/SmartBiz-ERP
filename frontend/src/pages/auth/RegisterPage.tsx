import { zodResolver } from '@hookform/resolvers/zod'
import { useMemo, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router'
import { z } from 'zod'
import { Field } from '@/components/forms/Field'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import type { AuthResponse } from '@/features/auth/types'
import { useAuth } from '@/features/auth/useAuth'
import { api } from '@/lib/api'
import { applyServerErrors } from '@/lib/forms'
import {
  browserLocale,
  browserTimezone,
  currencyOptions,
  MONTHS,
  proposedCurrency,
  timezoneOptions,
} from '@/lib/intl'
import { AuthLayout } from './AuthLayout'

const schema = z.object({
  full_name: z.string().min(1, 'Enter your name.'),
  email: z.email('Enter a valid email.'),
  password: z.string().min(10, 'Use at least 10 characters.'),
  organization_name: z.string().min(1, 'Enter your organization name.'),
  base_currency: z.string().regex(/^[A-Z]{3}$/, 'Choose a currency.'),
  locale: z.string().min(2),
  timezone: z.string().min(1),
  fiscal_year_start_month: z.coerce.number<number>().int().min(1).max(12),
})
type Values = z.infer<typeof schema>
const FIELDS = Object.keys(schema.shape)

export function RegisterPage() {
  const { acceptAuth } = useAuth()
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const currencies = useMemo(() => currencyOptions(), [])
  const zones = useMemo(() => timezoneOptions(), [])
  const locale = browserLocale()

  // Proposals come from the browser; nothing is assumed about the country.
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      base_currency: proposedCurrency(locale),
      locale,
      timezone: browserTimezone(),
      fiscal_year_start_month: 1,
    },
  })
  const e = form.formState.errors

  const onSubmit = form.handleSubmit(async (v) => {
    setError(null)
    try {
      const res = await api.post<AuthResponse>('auth/register/', v, { noOrg: true })
      await acceptAuth(res)
      navigate('/', { replace: true })
    } catch (err) {
      setError(applyServerErrors(err, form.setError, FIELDS))
    }
  })

  return (
    <AuthLayout
      title="Create your organization"
      subtitle="You'll be its owner. You can invite your team afterwards."
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" className="text-primary hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        {error && <Alert>{error}</Alert>}
        <Field label="Your name" htmlFor="full_name" error={e.full_name?.message}>
          <Input id="full_name" autoComplete="name" {...form.register('full_name')} />
        </Field>
        <Field label="Work email" htmlFor="email" error={e.email?.message}>
          <Input id="email" type="email" autoComplete="email" {...form.register('email')} />
        </Field>
        <Field
          label="Password"
          htmlFor="password"
          error={e.password?.message}
          hint="At least 10 characters; avoid common passwords."
        >
          <Input
            id="password"
            type="password"
            autoComplete="new-password"
            {...form.register('password')}
          />
        </Field>
        <hr className="border-border" />
        <Field
          label="Organization name"
          htmlFor="organization_name"
          error={e.organization_name?.message}
        >
          <Input id="organization_name" {...form.register('organization_name')} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Base currency" htmlFor="base_currency" error={e.base_currency?.message}>
            <Select id="base_currency" {...form.register('base_currency')}>
              {currencies.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Fiscal year starts" htmlFor="fy" error={e.fiscal_year_start_month?.message}>
            <Select id="fy" {...form.register('fiscal_year_start_month')}>
              {MONTHS.map((m, i) => (
                <option key={m} value={i + 1}>
                  {m}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Timezone" htmlFor="timezone" error={e.timezone?.message}>
            <Select id="timezone" {...form.register('timezone')}>
              {zones.map((z) => (
                <option key={z} value={z}>
                  {z}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Locale" htmlFor="locale" error={e.locale?.message} hint="e.g. en-PK, en-US">
            <Input id="locale" {...form.register('locale')} />
          </Field>
        </div>
        <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
          {form.formState.isSubmitting ? 'Creating…' : 'Create organization'}
        </Button>
      </form>
    </AuthLayout>
  )
}
