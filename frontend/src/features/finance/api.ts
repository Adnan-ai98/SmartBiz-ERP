import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export type AccountType = 'asset' | 'liability' | 'equity' | 'income' | 'expense'

export interface Account {
  id: string
  code: string
  name: string
  account_type: AccountType
  subtype: string
  parent: string | null
  is_postable: boolean
  is_active: boolean
  description: string
  balance: string | null
}

export interface Period {
  id: string
  name: string
  start_date: string
  end_date: string
  status: 'open' | 'closed'
}

export interface FiscalYear {
  id: string
  name: string
  start_date: string
  end_date: string
  is_closed: boolean
  periods: Period[]
}

export interface EntryRef {
  id: string
  number: string
}

export interface JournalLine {
  id: string
  line_no: number
  account: Pick<Account, 'id' | 'code' | 'name' | 'account_type'>
  debit: string
  credit: string
  description: string
}

export interface JournalEntry {
  id: string
  journal: string
  number: string
  entry_date: string
  period: string | null
  status: 'draft' | 'posted'
  memo: string
  source_type: string
  source_id: string | null
  reverses_entry: EntryRef | null
  reversed_by_entry: EntryRef | null
  posted_at: string | null
  posted_by: string | null
  total: string
  lines: JournalLine[]
  created_at: string
}

export interface TaxRate {
  id: string
  name: string
  rate: string
  sales_tax_account: string | null
  purchase_tax_account: string | null
  is_active: boolean
}

export interface PaymentMethod {
  id: string
  name: string
  category: string
  default_account: string
  is_active: boolean
}

export interface TrialBalance {
  as_of: string | null
  rows: {
    account_id: string
    code: string
    name: string
    account_type: AccountType
    debit: string
    credit: string
  }[]
  total_debit: string
  total_credit: string
  balanced: boolean
}

export interface Ledger {
  account: { id: string; code: string; name: string }
  opening_balance: string
  closing_balance: string
  lines: {
    entry_id: string
    number: string
    date: string
    memo: string
    description: string
    debit: string
    credit: string
    balance: string
    source_type: string
  }[]
}

export interface Reconciliation {
  as_of: string | null
  inventory_account: { id: string; code: string; name: string }
  ledger_balance: string
  stock_valuation: string
  difference: string
  reconciled: boolean
  unposted_movements: {
    id: string
    movement_type: string
    movement_date: string
    total_cost: string
    product__sku: string
  }[]
  entries_without_movements: {
    entry_id: string
    entry__number: string
    entry__entry_date: string
    debit: string
    credit: string
  }[]
}

export interface PostingConfig {
  roles: string[]
  accounts: Record<string, string>
}

export const financeKeys = {
  all: ['finance'] as const,
  accounts: ['finance', 'accounts'] as const,
  ledger: (id: string, f: Record<string, string>) => ['finance', 'ledger', id, f] as const,
  entries: (f: Record<string, string | number>) => ['finance', 'entries', f] as const,
  entry: (id: string) => ['finance', 'entry', id] as const,
  fiscalYears: ['finance', 'fiscal-years'] as const,
  taxRates: ['finance', 'tax-rates'] as const,
  paymentMethods: ['finance', 'payment-methods'] as const,
  trialBalance: (asOf: string) => ['finance', 'trial-balance', asOf] as const,
  reconciliation: (asOf: string) => ['finance', 'reconciliation', asOf] as const,
  postingConfig: ['finance', 'posting-config'] as const,
}

export const useAccounts = (enabled = true) =>
  useQuery({
    queryKey: financeKeys.accounts,
    queryFn: () => api.get<Account[]>('finance/accounts/'),
    enabled,
  })

export const useLedger = (id: string, f: Record<string, string>) =>
  useQuery({
    queryKey: financeKeys.ledger(id, f),
    queryFn: () => api.get<Ledger>(`finance/accounts/${id}/ledger/`, { query: f }),
  })

export const useEntries = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: financeKeys.entries(f),
    queryFn: () => api.get<Paginated<JournalEntry>>('finance/journal-entries/', { query: f }),
  })

export const useEntry = (id: string) =>
  useQuery({
    queryKey: financeKeys.entry(id),
    queryFn: () => api.get<JournalEntry>(`finance/journal-entries/${id}/`),
  })

export const useFiscalYears = () =>
  useQuery({
    queryKey: financeKeys.fiscalYears,
    queryFn: () => api.get<FiscalYear[]>('finance/fiscal-years/'),
  })

export const useTaxRates = (enabled = true) =>
  useQuery({
    queryKey: financeKeys.taxRates,
    queryFn: () => api.get<TaxRate[]>('finance/tax-rates/'),
    enabled,
  })

export const usePaymentMethods = () =>
  useQuery({
    queryKey: financeKeys.paymentMethods,
    queryFn: () => api.get<PaymentMethod[]>('finance/payment-methods/'),
  })

export const useTrialBalance = (asOf: string) =>
  useQuery({
    queryKey: financeKeys.trialBalance(asOf),
    queryFn: () =>
      api.get<TrialBalance>('finance/reports/trial-balance/', { query: { as_of: asOf } }),
  })

export const useReconciliation = (asOf: string) =>
  useQuery({
    queryKey: financeKeys.reconciliation(asOf),
    queryFn: () =>
      api.get<Reconciliation>('finance/reports/inventory-reconciliation/', {
        query: { as_of: asOf },
      }),
  })

export const usePostingConfig = () =>
  useQuery({
    queryKey: financeKeys.postingConfig,
    queryFn: () => api.get<PostingConfig>('finance/posting-config/'),
  })

export const ACCOUNT_TYPES: { value: AccountType; label: string }[] = [
  { value: 'asset', label: 'Assets' },
  { value: 'liability', label: 'Liabilities' },
  { value: 'equity', label: 'Equity' },
  { value: 'income', label: 'Income' },
  { value: 'expense', label: 'Expenses' },
]

// ------------------------------------------------------------------ Phase 5 statements
/** Report amounts arrive as JSON numbers or decimal strings. */
export type Amount = string | number

export interface StatementRow {
  account_id: string | null
  code: string
  name: string
  account_type: AccountType
  subtype: string
  amount: Amount
}

export interface StatementSection {
  rows: StatementRow[]
  total: Amount
}

export interface ProfitAndLoss {
  from: string | null
  to: string | null
  revenue: StatementSection
  cost_of_sales: StatementSection
  gross_profit: Amount
  operating_expenses: StatementSection
  net_profit: Amount
}

export interface BalanceSheet {
  as_of: string
  fiscal_year_start: string
  assets: StatementSection
  liabilities: StatementSection
  equity: StatementSection
  total_assets: Amount
  total_liabilities_and_equity: Amount
  difference: Amount
  balanced: boolean
}

export const AGING_BUCKETS = ['current', '1_30', '31_60', '61_90', 'over_90'] as const
export type AgingBucket = (typeof AGING_BUCKETS)[number]
export const AGING_LABELS: Record<AgingBucket, string> = {
  current: 'Not due',
  '1_30': '1 to 30 days',
  '31_60': '31 to 60 days',
  '61_90': '61 to 90 days',
  over_90: 'Over 90 days',
}

export type AgingPartner = { id: string; name: string; total: Amount } & Record<AgingBucket, Amount>

export interface AgingDocument {
  id: string
  number: string
  partner_id: string
  partner_name: string
  date: string
  due_date: string | null
  total: Amount
  open_amount: Amount
  days_overdue: number
  bucket: AgingBucket
}

export interface Aging {
  as_of: string
  buckets: AgingBucket[]
  totals: Record<AgingBucket | 'total', Amount>
  overdue_total: Amount
  customers?: AgingPartner[]
  suppliers?: AgingPartner[]
  documents: AgingDocument[]
}

export const useProfitAndLoss = (from: string, to: string) =>
  useQuery({
    queryKey: ['finance', 'profit-and-loss', from, to],
    queryFn: () =>
      api.get<ProfitAndLoss>('finance/reports/profit-and-loss/', { query: { from, to } }),
  })

export const useBalanceSheet = (asOf: string) =>
  useQuery({
    queryKey: ['finance', 'balance-sheet', asOf],
    queryFn: () =>
      api.get<BalanceSheet>('finance/reports/balance-sheet/', { query: { as_of: asOf } }),
  })

export const useAging = (kind: 'ar' | 'ap', asOf: string) =>
  useQuery({
    queryKey: ['finance', 'aging', kind, asOf],
    queryFn: () => api.get<Aging>(`finance/reports/${kind}-aging/`, { query: { as_of: asOf } }),
  })
