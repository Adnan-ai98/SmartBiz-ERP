/** Reports (RPT-01..05) and the owner's full data export (ADM-11). */
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { DateRangeFilter } from '@/components/common/DateRangeFilter'
import { presetRange, type Preset } from '@/lib/dateRange'
import { EmptyRow } from '@/components/common/PageToolbar'
import { Field } from '@/components/forms/Field'
import { Alert, ErrorAlert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { Table, Td, Th } from '@/components/ui/table'
import { useAuth } from '@/features/auth/useAuth'
import {
  reportKeys,
  useExports,
  useReport,
  useReportCatalog,
  type ReportColumn,
  type ReportExport,
} from '@/features/reports/api'
import { useFormat } from '@/hooks/useFormat'
import { api, downloadFile } from '@/lib/api'
import { todayIn } from '@/lib/errors'
import { useInvalidatingMutation } from '@/lib/mutation'

const EXPORTS_CHANGED = [reportKeys.exports] as const

export function ReportsHomePage() {
  const catalog = useReportCatalog()
  const groups = new Map<string, NonNullable<typeof catalog.data>['reports']>()
  for (const r of catalog.data?.reports ?? []) {
    groups.set(r.module, [...(groups.get(r.module) ?? []), r])
  }
  const allData = useInvalidatingMutation(
    () => api.post<ReportExport>('reports/exports/', { report_key: 'organization_data' }),
    EXPORTS_CHANGED,
  )
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Reports</h1>
        <p className="text-sm text-muted-foreground">
          Only reports your role can see are listed. Every report can be downloaded as CSV.
        </p>
      </div>
      <ErrorAlert error={catalog.error} />
      {catalog.data && catalog.data.reports.length === 0 && (
        <Alert tone="info">Your role doesn't include any reports.</Alert>
      )}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {[...groups.entries()].map(([module, reports]) => (
          <Card key={module}>
            <CardHeader>
              <CardTitle className="text-base">{module}</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="space-y-2 text-sm">
                {reports.map((r) => (
                  <li key={r.key}>
                    <Link to={`/reports/${r.slug}`} className="font-medium hover:underline">
                      {r.title}
                    </Link>
                    <p className="text-xs text-muted-foreground">{r.description}</p>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>
      {catalog.data?.can_export_all_data && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Export all organization data</CardTitle>
            <CardDescription>
              A ZIP with one CSV per table (customers, products, invoices, journal and more).
              Secrets such as webhook keys are left out. Only the owner can do this.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <ErrorAlert error={allData.error} />
            <Button disabled={allData.isPending} onClick={() => allData.mutate()}>
              Prepare data export
            </Button>
          </CardContent>
        </Card>
      )}
      <ExportsList />
    </div>
  )
}

function ExportsList() {
  const fmt = useFormat()
  const exports = useExports()
  const rows = exports.data?.results ?? []
  if (!exports.data || rows.length === 0) return null
  return (
    <section className="space-y-2">
      <h2 className="font-semibold">Your exports</h2>
      <p className="text-xs text-muted-foreground">
        Files are kept for 7 days. Download links expire after 15 minutes; reload to get a new one.
      </p>
      <Table>
        <thead>
          <tr>
            <Th>Report</Th>
            <Th>Requested</Th>
            <Th>Status</Th>
            <Th className="text-right">Rows</Th>
            <Th />
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id}>
              <Td>{e.report_key.replaceAll('_', ' ')}</Td>
              <Td>{fmt.date(e.created_at)}</Td>
              <Td>
                <Badge
                  tone={e.status === 'done' ? 'success' : e.status === 'failed' ? 'danger' : 'info'}
                >
                  {e.status}
                </Badge>
                {e.error && <span className="ml-2 text-xs text-destructive">{e.error}</span>}
              </Td>
              <Td className="text-right tabular-nums">{e.row_count}</Td>
              <Td className="text-right">
                {e.download_url && (
                  <a className="text-sm underline" href={e.download_url}>
                    Download
                  </a>
                )}
              </Td>
            </tr>
          ))}
          {rows.length === 0 && <EmptyRow cols={5}>No exports yet.</EmptyRow>}
        </tbody>
      </Table>
    </section>
  )
}

function Cell({ col, value }: { col: ReportColumn; value: unknown }) {
  const fmt = useFormat()
  if (value === null || value === undefined || value === '') return <>—</>
  if (col.type === 'money') return <>{fmt.money(String(value))}</>
  if (col.type === 'number') return <>{fmt.qty(String(value))}</>
  if (col.type === 'date') return <>{fmt.date(String(value))}</>
  return <>{String(value)}</>
}

export function ReportViewerPage() {
  const { slug = '' } = useParams()
  const { organization, can } = useAuth()
  const catalog = useReportCatalog()
  const info = catalog.data?.reports.find((r) => r.slug === slug)
  const today = todayIn(organization?.timezone)
  const fiscal = organization?.fiscal_year_start_month ?? 1
  const [preset, setPreset] = useState<Preset>('this_month')
  const [range, setRange] = useState(() => presetRange('this_month', today, fiscal))
  const [asOf, setAsOf] = useState(today)
  const [grain, setGrain] = useState('month')
  const params: Record<string, string> = {}
  if (info?.params.includes('from')) Object.assign(params, range)
  if (info?.params.includes('as_of')) params.as_of = asOf
  if (info?.params.includes('grain')) params.grain = grain
  const report = useReport(info ? slug : '', params)
  const [downloadError, setDownloadError] = useState<unknown>(null)
  const background = useInvalidatingMutation(
    () => api.post<ReportExport>('reports/exports/', { report_key: info?.key, params }),
    EXPORTS_CHANGED,
  )
  if (catalog.data && !info)
    return <Alert tone="danger">This report doesn't exist or your role can't view it.</Alert>
  const r = report.data
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to="/reports" className="text-sm text-muted-foreground">
            ← Reports
          </Link>
          <h1 className="text-2xl font-semibold">{info?.title ?? 'Report'}</h1>
          <p className="text-sm text-muted-foreground">{info?.description}</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          {info?.params.includes('from') && (
            <DateRangeFilter
              preset={preset}
              range={range}
              today={today}
              fiscalStartMonth={fiscal}
              onChange={(p, v) => {
                setPreset(p)
                setRange(v)
              }}
            />
          )}
          {info?.params.includes('as_of') && (
            <Field label="As of" htmlFor="rp-asof">
              <Input
                id="rp-asof"
                type="date"
                className="w-40"
                value={asOf}
                onChange={(e) => setAsOf(e.target.value)}
              />
            </Field>
          )}
          {info?.params.includes('grain') && (
            <Select
              aria-label="Group by"
              className="w-32"
              value={grain}
              onChange={(e) => setGrain(e.target.value)}
            >
              <option value="day">Day</option>
              <option value="week">Week</option>
              <option value="month">Month</option>
            </Select>
          )}
          <Button
            variant="outline"
            onClick={() => {
              setDownloadError(null)
              downloadFile(`reports/${slug}/`, { ...params, export: 'csv' }, `${slug}.csv`).catch(
                setDownloadError,
              )
            }}
          >
            Download CSV
          </Button>
          {can('reports.export_data') && (
            <Button
              variant="outline"
              disabled={background.isPending}
              onClick={() => background.mutate()}
            >
              Export in background
            </Button>
          )}
        </div>
      </div>
      <ErrorAlert error={report.error ?? downloadError ?? background.error} />
      {background.isSuccess && (
        <Alert tone="success">
          Export started. It appears under <Link to="/reports">Your exports</Link> when ready.
        </Alert>
      )}
      {r?.meta.balanced === false && (
        <Alert tone="danger">This statement doesn't balance. Check the ledger.</Alert>
      )}
      {r && (
        <div className="overflow-x-auto">
          <Table>
            <thead>
              <tr>
                {r.columns.map((c) => (
                  <Th
                    key={c.key}
                    className={c.type === 'money' || c.type === 'number' ? 'text-right' : ''}
                  >
                    {c.label}
                  </Th>
                ))}
              </tr>
            </thead>
            <tbody>
              {r.rows.map((row, i) => (
                <tr key={i}>
                  {r.columns.map((c) => (
                    <Td
                      key={c.key}
                      className={
                        c.type === 'money' || c.type === 'number' ? 'text-right tabular-nums' : ''
                      }
                    >
                      <Cell col={c} value={row[c.key]} />
                    </Td>
                  ))}
                </tr>
              ))}
              {r.rows.length === 0 && (
                <EmptyRow cols={r.columns.length}>Nothing for these dates.</EmptyRow>
              )}
            </tbody>
            {r.columns.some((c) => c.key in r.totals) && r.rows.length > 0 && (
              <tfoot>
                <tr className="font-semibold">
                  {r.columns.map((c, i) => (
                    <Td
                      key={c.key}
                      className={
                        c.type === 'money' || c.type === 'number' ? 'text-right tabular-nums' : ''
                      }
                    >
                      {i === 0 ? (
                        'Total'
                      ) : c.key in r.totals ? (
                        <Cell col={c} value={r.totals[c.key]} />
                      ) : (
                        ''
                      )}
                    </Td>
                  ))}
                </tr>
              </tfoot>
            )}
          </Table>
          {['gross_profit', 'net_profit', 'total_assets', 'total_liabilities_and_equity'].some(
            (k) => k in r.totals,
          ) && (
            <dl className="mt-3 grid max-w-md grid-cols-2 gap-y-1 text-sm">
              {Object.entries(r.totals).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-muted-foreground">{k.replaceAll('_', ' ')}</dt>
                  <dd className="text-right font-semibold tabular-nums">
                    <Cell col={{ key: k, label: k, type: 'money' }} value={v} />
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}
    </div>
  )
}
