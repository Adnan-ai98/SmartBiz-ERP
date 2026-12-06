import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface Meta {
  name: string
  api_version: string
  debug: boolean
}
export interface Readiness {
  status: 'ok' | 'degraded'
  checks: Record<string, string>
}

export function useMeta() {
  return useQuery({ queryKey: ['meta'], queryFn: () => api.get<Meta>('meta/', { noOrg: true }) })
}

export function useReadiness() {
  return useQuery({
    queryKey: ['health', 'ready'],
    queryFn: async () => {
      // /health/ready/ returns 503 with a JSON body when degraded; show it too.
      const res = await fetch('/health/ready/')
      return (await res.json()) as Readiness
    },
    refetchInterval: 30_000,
  })
}
