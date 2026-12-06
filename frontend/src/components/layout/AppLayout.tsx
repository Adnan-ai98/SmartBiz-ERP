import { Menu, X } from 'lucide-react'
import { useState } from 'react'
import { NavLink, Outlet } from 'react-router'
import { useAuth } from '@/features/auth/useAuth'
import { cn } from '@/lib/utils'
import { BriefcaseIcon, NAV_ITEMS, CURRENT_PHASE } from './nav'
import { OrgSwitcher } from './OrgSwitcher'
import { UserMenu } from './UserMenu'

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { can, organization } = useAuth()
  return (
    <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Main">
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon
        if (item.phase > CURRENT_PHASE) {
          return (
            <span
              key={item.to}
              className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium text-slate-500/80"
              title={`Arrives in phase ${item.phase}`}
            >
              <Icon className="size-4" aria-hidden />
              {item.label}
              <span className="ml-auto text-[10px] uppercase">P{item.phase}</span>
            </span>
          )
        }
        if (item.anyOf && !(organization && item.anyOf.some((c) => can(c)))) return null
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === '/'}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                'group flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium text-slate-300/85 transition-all duration-150 hover:bg-white/8 hover:text-white',
                isActive && 'bg-blue-500/15 text-white shadow-[inset_3px_0_0_#60a5fa] hover:bg-blue-500/20',
              )
            }
          >
            <Icon className="size-4" aria-hidden />
            {item.label}
          </NavLink>
        )
      })}
    </nav>
  )
}

export function AppLayout() {
  const [open, setOpen] = useState(false)
  const { organization } = useAuth()
  return (
    <div className="flex h-full bg-[#f5f7fb]">
      <aside className="hidden w-[264px] shrink-0 flex-col bg-[#111827] text-white md:flex">
        <div className="flex h-[72px] items-center gap-3 border-b border-white/10 px-5">
          <span className="flex size-9 items-center justify-center rounded-xl bg-blue-500 text-white shadow-lg shadow-blue-950/30">
            <BriefcaseIcon className="size-5" aria-hidden />
          </span>
          <span className="text-[15px] font-semibold tracking-tight">SmartBiz <span className="text-blue-300">ERP</span></span>
        </div>
        <div className="px-5 pb-1 pt-5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Workspace</div>
        <Sidebar />
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/30" onClick={() => setOpen(false)} />
          <aside className="relative flex w-64 flex-col bg-[#111827] text-white shadow-xl">
            <div className="flex h-14 items-center gap-3 border-b border-white/10 px-4 font-semibold">
              <span className="flex size-8 items-center justify-center rounded-lg bg-blue-500"><BriefcaseIcon className="size-4" aria-hidden /></span>
              SmartBiz <span className="text-blue-300">ERP</span>
              <button className="ml-auto rounded-lg p-1.5 text-slate-300 hover:bg-white/10" onClick={() => setOpen(false)} aria-label="Close navigation"><X className="size-4" /></button>
            </div>
            <div className="px-5 pb-1 pt-5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Workspace</div>
            <Sidebar onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-[72px] shrink-0 items-center gap-3 border-b border-slate-200/80 bg-white/90 px-4 backdrop-blur-xl md:px-8">
          <button
            className="rounded-md p-2 hover:bg-muted md:hidden"
            onClick={() => setOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="size-5" />
          </button>
          <OrgSwitcher />
          <div className="ml-auto">
            <UserMenu />
          </div>
        </header>
        <main className="flex-1 overflow-y-auto px-4 py-6 md:px-8 md:py-8">
          {organization ? (
            <Outlet />
          ) : (
            <div className="mx-auto max-w-md py-16 text-center text-sm text-muted-foreground">
              You're not an active member of any organization. Ask an admin for an invitation.
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
