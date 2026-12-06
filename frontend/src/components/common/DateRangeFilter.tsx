import { Input, Select } from '@/components/ui/input'
import { presetRange, type Preset } from '@/lib/dateRange'

export function DateRangeFilter({
  preset,
  range,
  onChange,
  today,
  fiscalStartMonth,
}: {
  preset: Preset
  range: { from: string; to: string }
  onChange: (preset: Preset, range: { from: string; to: string }) => void
  today: string
  fiscalStartMonth?: number
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Select
        aria-label="Period"
        className="w-40"
        value={preset}
        onChange={(e) => {
          const p = e.target.value as Preset
          onChange(p, p === 'custom' ? range : presetRange(p, today, fiscalStartMonth))
        }}
      >
        <option value="this_month">This month</option>
        <option value="last_month">Last month</option>
        <option value="this_quarter">This quarter</option>
        <option value="this_year">This fiscal year</option>
        <option value="custom">Custom…</option>
      </Select>
      {preset === 'custom' && (
        <>
          <Input
            aria-label="From"
            type="date"
            className="w-40"
            value={range.from}
            max={range.to}
            onChange={(e) => onChange('custom', { ...range, from: e.target.value })}
          />
          <Input
            aria-label="To"
            type="date"
            className="w-40"
            value={range.to}
            min={range.from}
            onChange={(e) => onChange('custom', { ...range, to: e.target.value })}
          />
        </>
      )}
    </div>
  )
}
