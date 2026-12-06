import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export type DeliveryStatus = 'pending' | 'retrying' | 'succeeded' | 'dead'

export interface WebhookSubscription {
  id: string
  name: string
  target_url: string
  event_types: string[]
  is_active: boolean
  disabled_reason: string
  secret_rotated_at: string | null
  stats: Record<DeliveryStatus, number>
  created_at: string
}

export interface OutboxEvent {
  id: string
  event_type: string
  event_version: number
  status: string
  occurred_at: string
  dispatched_at: string | null
  payload: Record<string, unknown>
  delivery_count: number
}

export interface WebhookDelivery {
  id: string
  event: { id: string; event_type: string; occurred_at: string }
  subscription: { id: string; name: string }
  status: DeliveryStatus
  attempt_count: number
  next_attempt_at: string | null
  last_attempt_at: string | null
  last_status_code: number | null
  last_error: string
  last_duration_ms: number | null
  succeeded_at: string | null
  created_at: string
}

export interface ApiKey {
  id: string
  name: string
  prefix: string
  permission_codes: string[]
  allowed_ips: string[]
  status: 'active' | 'revoked' | 'expired'
  last_used_at: string | null
  expires_at: string | null
  revoked_at: string | null
  created_at: string
}

export interface ApiKeyCreated extends ApiKey {
  key: string
  signing_secret: string
}

export interface InboundEvent {
  id: string
  api_key: { id: string; name: string; prefix: string } | null
  source: string
  idempotency_key: string
  action: string
  payload: Record<string, unknown>
  status: string
  error: string
  response_status: number | null
  received_at: string
  processed_at: string | null
}

export interface EventType {
  event_type: string
  description: string
}

type Filters = Record<string, string | number>

export const AUTOMATION_KEYS = [['automation']] as const

export const useWebhooks = () =>
  useQuery({
    queryKey: ['automation', 'webhooks'],
    queryFn: () => api.get<WebhookSubscription[]>('automation/webhooks/'),
  })

export const useEventTypes = (enabled = true) =>
  useQuery({
    queryKey: ['automation', 'event-types'],
    queryFn: () => api.get<EventType[]>('automation/event-types/'),
    enabled,
    staleTime: Infinity,
  })

export const useOutboxEvents = (f: Filters) =>
  useQuery({
    queryKey: ['automation', 'events', f],
    queryFn: () => api.get<Paginated<OutboxEvent>>('automation/events/', { query: f }),
  })

export const useDeliveries = (f: Filters) =>
  useQuery({
    queryKey: ['automation', 'deliveries', f],
    queryFn: () => api.get<Paginated<WebhookDelivery>>('automation/deliveries/', { query: f }),
  })

export const useApiKeys = () =>
  useQuery({
    queryKey: ['automation', 'api-keys'],
    queryFn: () => api.get<ApiKey[]>('automation/api-keys/'),
  })

export const useInboundEvents = (f: Filters) =>
  useQuery({
    queryKey: ['automation', 'inbound', f],
    queryFn: () => api.get<Paginated<InboundEvent>>('automation/inbound-events/', { query: f }),
  })
