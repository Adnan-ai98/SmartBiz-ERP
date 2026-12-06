import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export interface Ref {
  id: string
  name: string
}
export interface NumberRef {
  id: string
  number: string
}
export interface ProductRef {
  id: string
  sku: string
  name: string
}

export type OrderStatus = 'draft' | 'confirmed' | 'closed' | 'cancelled'
export type DocStatus = 'draft' | 'posted' | 'cancelled'
export type PaymentStatus = 'unpaid' | 'partial' | 'paid'

export interface SalesOrderLine {
  id: string
  line_no: number
  product: ProductRef | null
  description: string
  quantity: string
  unit_price: string
  tax_rate: Ref | null
  tax_percent: string
  subtotal: string
  tax_amount: string
  total: string
  is_stock: boolean
  quantity_delivered: string
  quantity_returned: string
  quantity_invoiced: string
  quantity_invoiceable: string
}

export interface DeliveryLine {
  id: string
  order_line: string
  product: ProductRef
  quantity: string
  unit_cost: string
  cost_total: string
  quantity_returned: string
  value_returned: string
}

export interface Delivery {
  id: string
  number: string
  status: DocStatus
  sales_order: { id: string; number: string; customer: Ref }
  warehouse: Ref
  delivery_date: string
  notes: string
  cost_total: string
  journal_entry: NumberRef | null
  posted_at: string | null
  lines: DeliveryLine[]
}

export interface SalesOrder {
  id: string
  number: string
  customer: Ref
  status: OrderStatus
  order_date: string
  expected_delivery_date: string | null
  customer_reference: string
  subtotal: string
  tax_total: string
  grand_total: string
  created_at: string
}

export type QuoteStatus = 'draft' | 'sent' | 'accepted' | 'rejected' | 'expired'

export interface QuotationLine {
  id: string
  line_no: number
  product: ProductRef | null
  description: string
  quantity: string
  unit_price: string
  tax_rate: Ref | null
  tax_percent: string
  subtotal: string
  tax_amount: string
  total: string
}

export interface Quotation {
  id: string
  number: string
  customer: Ref
  status: QuoteStatus
  quote_date: string
  valid_until: string | null
  customer_reference: string
  subtotal: string
  tax_total: string
  grand_total: string
  sales_order: { id: string; number: string; status: OrderStatus } | null
  created_at: string
}

export interface QuotationDetail extends Quotation {
  warehouse: Ref | null
  salesperson: { id: string; full_name: string } | null
  notes: string
  sent_at: string | null
  decided_at: string | null
  lines: QuotationLine[]
}

export interface SalesOrderDetail extends SalesOrder {
  source_quotation?: NumberRef | null
  warehouse: Ref
  salesperson: { id: string; full_name: string } | null
  notes: string
  lines: SalesOrderLine[]
  deliveries: Delivery[]
  invoices: {
    id: string
    number: string
    status: DocStatus
    grand_total: string
    payment_status: PaymentStatus
  }[]
  returns: {
    id: string
    number: string
    status: DocStatus
    return_date: string
    value_total: string
  }[]
}

export interface InvoiceLine {
  id: string
  line_no: number
  order_line: string | null
  product: ProductRef | null
  description: string
  quantity: string
  unit_price: string
  tax_rate: Ref | null
  tax_percent: string
  subtotal: string
  tax_amount: string
  total: string
  quantity_credited: string
}

export interface Invoice {
  id: string
  number: string
  customer: Ref
  sales_order: NumberRef | null
  status: DocStatus
  invoice_date: string
  due_date: string | null
  customer_reference: string
  subtotal: string
  tax_total: string
  grand_total: string
  amount_paid: string
  amount_credited: string
  amount_due: string
  payment_status: PaymentStatus
  created_at: string
}

export interface InvoiceDetail extends Invoice {
  notes: string
  journal_entry: NumberRef | null
  posted_at: string | null
  lines: InvoiceLine[]
  payments: { id: string; number: string; payment_date: string; amount: string }[]
  credit_notes: {
    id: string
    number: string
    status: DocStatus
    credit_date: string
    reason: string
    grand_total: string
  }[]
}

export interface SalesReturn {
  id: string
  number: string
  status: DocStatus
  sales_order: { id: string; number: string; customer: Ref }
  delivery: NumberRef
  return_date: string
  reason: string
  value_total: string
  journal_entry: NumberRef | null
  lines: { id: string; product: ProductRef; quantity: string; unit_cost: string; value: string }[]
}

export interface CreditNote {
  id: string
  number: string
  status: DocStatus
  invoice: NumberRef
  customer: Ref
  credit_date: string
  reason: string
  grand_total: string
  journal_entry: NumberRef | null
}

export interface CustomerPayment {
  id: string
  number: string
  customer: Ref
  payment_date: string
  payment_method: Ref
  amount: string
  reference: string
  journal_entry: NumberRef | null
  allocations: { id: string; invoice: NumberRef; amount: string }[]
}

export interface SubledgerCheck {
  account: { id: string; code: string; name: string }
  ledger_balance: string
  subledger_balance: string
  difference: string
  reconciled: boolean
}

export interface PendingDecision {
  id: string
  title: string
  question: string
  blocked: string
  status: 'pending' | 'approved'
  /** The approved rule, once decided. */
  resolution: string
}

type Filters = Record<string, string | number>

export const salesKeys = {
  all: ['sales'] as const,
  quotations: (f: Filters) => ['sales', 'quotations', f] as const,
  quotation: (id: string) => ['sales', 'quotation', id] as const,
  orders: (f: Filters) => ['sales', 'orders', f] as const,
  order: (id: string) => ['sales', 'order', id] as const,
  invoices: (f: Filters) => ['sales', 'invoices', f] as const,
  invoice: (id: string) => ['sales', 'invoice', id] as const,
  deliveries: (f: Filters) => ['sales', 'deliveries', f] as const,
  returns: (f: Filters) => ['sales', 'returns', f] as const,
  creditNotes: (f: Filters) => ['sales', 'credit-notes', f] as const,
  payments: (f: Filters) => ['sales', 'payments', f] as const,
  receivables: ['sales', 'receivables-reconciliation'] as const,
}

/** Sales documents move stock and post to the ledger, so refresh those too. */
export const SALES_CHANGED = [['sales'], ['inventory'], ['finance'], ['crm']] as const

export const useQuotations = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.quotations(f),
    queryFn: () => api.get<Paginated<Quotation>>('sales/quotations/', { query: f }),
  })

export const useQuotation = (id: string) =>
  useQuery({
    queryKey: salesKeys.quotation(id),
    queryFn: () => api.get<QuotationDetail>(`sales/quotations/${id}/`),
    enabled: !!id,
  })

export const useSalesOrders = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.orders(f),
    queryFn: () => api.get<Paginated<SalesOrder>>('sales/orders/', { query: f }),
  })

export const useSalesOrder = (id: string) =>
  useQuery({
    queryKey: salesKeys.order(id),
    queryFn: () => api.get<SalesOrderDetail>(`sales/orders/${id}/`),
    enabled: !!id,
  })

export const useInvoices = (f: Filters, enabled = true) =>
  useQuery({
    queryKey: salesKeys.invoices(f),
    queryFn: () => api.get<Paginated<Invoice>>('sales/invoices/', { query: f }),
    enabled,
  })

export const useInvoice = (id: string) =>
  useQuery({
    queryKey: salesKeys.invoice(id),
    queryFn: () => api.get<InvoiceDetail>(`sales/invoices/${id}/`),
  })

export const useDeliveries = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.deliveries(f),
    queryFn: () => api.get<Paginated<Delivery>>('sales/deliveries/', { query: f }),
  })

export const useSalesReturns = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.returns(f),
    queryFn: () => api.get<Paginated<SalesReturn>>('sales/returns/', { query: f }),
  })

export const useCreditNotes = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.creditNotes(f),
    queryFn: () => api.get<Paginated<CreditNote>>('sales/credit-notes/', { query: f }),
  })

export const useCustomerPayments = (f: Filters) =>
  useQuery({
    queryKey: salesKeys.payments(f),
    queryFn: () => api.get<Paginated<CustomerPayment>>('sales/payments/', { query: f }),
  })

export const useReceivablesCheck = (enabled = true) =>
  useQuery({
    queryKey: salesKeys.receivables,
    queryFn: () => api.get<SubledgerCheck>('sales/reports/receivables-reconciliation/'),
    enabled,
  })

export const usePendingDecisions = () =>
  useQuery({
    queryKey: ['meta', 'decisions'],
    queryFn: () => api.get<{ results: PendingDecision[] }>('meta/decisions/'),
    staleTime: Infinity,
  })
