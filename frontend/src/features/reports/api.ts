import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export interface Range {
  from: string
  to: string
}

export interface Kpis {
  from: string
  to: string
  kpis: {
    revenue?: { value: string; previous: string; change_percent: string | null; invoices: number }
    receivables?: { value: string; overdue: string }
    payables?: { value: string; overdue: string }
    low_stock?: { value: number }
    open_sales_orders?: { value: number; amount: string }
    open_purchase_orders?: { value: number; amount: string }
  }
}

export interface ReportInfo {
  key: string
  slug: string
  title: string
  module: string
  description: string
  params: string[]
}

export interface ReportCatalog {
  reports: ReportInfo[]
  can_export_all_data: boolean
  can_export: boolean
}

export interface ReportColumn {
  key: string
  label: string
  type: 'text' | 'money' | 'number' | 'date' | 'percent'
}

export interface ReportData {
  key: string
  title: string
  params: Record<string, string>
  columns: ReportColumn[]
  rows: Record<string, string | number | null>[]
  totals: Record<string, string | number>
  meta: Record<string, unknown>
}

export interface ReportExport {
  id: string
  report_key: string
  params: Record<string, string>
  format: 'csv' | 'zip'
  status: 'pending' | 'running' | 'done' | 'failed'
  filename: string
  row_count: number
  error: string
  created_at: string
  finished_at: string | null
  download_url: string | null
}

export const reportKeys = {
  kpis: (r: Range) => ['reports', 'kpis', r] as const,
  chart: (name: string, r: Range) => ['reports', 'chart', name, r] as const,
  catalog: ['reports', 'catalog'] as const,
  report: (slug: string, p: Record<string, string>) => ['reports', 'run', slug, p] as const,
  exports: ['reports', 'exports'] as const,
}

export const useKpis = (r: Range) =>
  useQuery({
    queryKey: reportKeys.kpis(r),
    queryFn: () => api.get<Kpis>('reports/dashboard/kpis/', { query: { ...r } }),
  })

export const useChart = <T>(name: string, r: Range, enabled: boolean) =>
  useQuery({
    queryKey: reportKeys.chart(name, r),
    queryFn: () => api.get<T>(`reports/dashboard/charts/${name}/`, { query: { ...r } }),
    enabled,
  })

export const useReportCatalog = () =>
  useQuery({ queryKey: reportKeys.catalog, queryFn: () => api.get<ReportCatalog>('reports/') })

export const useReport = (slug: string, params: Record<string, string>) =>
  useQuery({
    queryKey: reportKeys.report(slug, params),
    queryFn: () => api.get<ReportData>(`reports/${slug}/`, { query: params }),
    enabled: !!slug,
  })

export const useExports = () =>
  useQuery({
    queryKey: reportKeys.exports,
    queryFn: () => api.get<Paginated<ReportExport>>('reports/exports/'),
    refetchInterval: (q) =>
      q.state.data?.results.some((e) => e.status === 'pending' || e.status === 'running')
        ? 2000
        : false,
  })
