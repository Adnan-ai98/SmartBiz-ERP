import type { ReactNode } from 'react'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

export function Alert({
  tone = 'danger',
  children,
  className,
}: {
  tone?: 'danger' | 'info' | 'success'
  children: ReactNode
  className?: string
}) {
  const tones = {
    danger: 'border-destructive/30 bg-destructive/5 text-destructive',
    info: 'border-primary/30 bg-primary/5 text-primary',
    success: 'border-success/30 bg-success/5 text-success',
  }
  return (
    <div role="alert" className={cn('rounded-md border px-3 py-2 text-sm', tones[tone], className)}>
      {children}
    </div>
  )
}

/**
 * Shows an API error with its request id so users can report it.
 * A "decision_pending" error is not a failure of the user's input: the action
 * waits on a business decision, so it gets its own explanation. Errors from an
 * approved business policy (D11, D12) get a short hint on what to do next.
 */
/** What to do next when an approved business policy stops an action. Nothing was posted. */
const POLICY_HINTS: Record<string, string> = {
  invoice_exceeds_delivery:
    'Stock items can be invoiced only up to what was delivered and not yet invoiced (policy D12). Deliver the goods first, or lower the quantity.',
  stock_invoice_requires_delivery:
    'Invoice stocked goods from their sales order after delivery (policy D12). Use a direct invoice only for services and other non-stock items.',
  price_variance_requires_approval:
    'The price difference from the goods receipt is above the tolerance (policy D11). A manager with the "approve price variance" permission must approve it first.',
  price_variance_self_approval:
    'Separation of duties (policy D11): the person who created or last edited a bill cannot approve or reject its price variance. Ask another authorized user.',
  price_variance_rejected:
    'The price variance was rejected (policy D11). Edit the bill to correct the price and save it; it is then assessed again.',
}

export function ErrorAlert({ error }: { error: unknown }) {
  if (!error) return null
  if (error instanceof ApiError && error.code === 'decision_pending') {
    const id = String(error.details.decision ?? '')
    return (
      <Alert tone="info">
        <p className="font-medium">Waiting on business decision {id}</p>
        <p>{error.message}</p>
        <p className="mt-1 text-xs opacity-80">
          Nothing was posted; the document stays a draft. This becomes possible once the decision is
          approved.
        </p>
      </Alert>
    )
  }
  if (error instanceof ApiError && POLICY_HINTS[error.code]) {
    return (
      <Alert tone="info">
        <p className="font-medium">{error.message}</p>
        <p className="mt-1 text-xs opacity-80">{POLICY_HINTS[error.code]}</p>
      </Alert>
    )
  }
  const msg = error instanceof Error ? error.message : 'Something went wrong.'
  const rid = error instanceof ApiError ? error.requestId : null
  return (
    <Alert>
      {msg}
      {rid && <span className="ml-2 text-xs opacity-70">(ref {rid.slice(0, 8)})</span>}
    </Alert>
  )
}
