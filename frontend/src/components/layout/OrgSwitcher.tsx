import { Building2 } from 'lucide-react'
import { useAuth } from '@/features/auth/useAuth'

export function OrgSwitcher() {
  const { memberships, organization, switchOrganization } = useAuth()
  if (!organization) return null
  if (memberships.length < 2) {
    return (
      <span className="flex items-center gap-2 text-sm font-medium">
        <Building2 className="size-4 text-muted-foreground" aria-hidden />
        {organization.name}
      </span>
    )
  }
  return (
    <label className="flex items-center gap-2 text-sm">
      <Building2 className="size-4 text-muted-foreground" aria-hidden />
      <span className="sr-only">Organization</span>
      <select
        aria-label="Switch organization"
        className="rounded-md border border-border bg-card px-2 py-1 text-sm font-medium"
        value={organization.id}
        onChange={(e) => switchOrganization(e.target.value)}
      >
        {memberships.map((m) => (
          <option key={m.organization.id} value={m.organization.id}>
            {m.organization.name}
          </option>
        ))}
      </select>
    </label>
  )
}
