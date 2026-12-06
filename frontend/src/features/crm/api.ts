import { useQuery } from '@tanstack/react-query'
import { api, type Paginated } from '@/lib/api'

export interface UserRef {
  id: string
  full_name: string
  email: string
}

export interface Customer {
  id: string
  code: string
  customer_type: 'company' | 'individual'
  name: string
  email: string
  phone: string
  tax_id: string
  billing_address: string
  shipping_address: string
  payment_terms_days: number
  credit_limit: string
  owner: string | null
  owner_detail: UserRef | null
  notes: string
  is_active: boolean
  created_at: string
}

export interface Contact {
  id: string
  customer: string
  first_name: string
  last_name: string
  email: string
  phone: string
  job_title: string
  is_primary: boolean
}

export type LeadStatus = 'new' | 'contacted' | 'qualified' | 'converted' | 'lost'

export interface Lead {
  id: string
  title: string
  company_name: string
  contact_name: string
  email: string
  phone: string
  source: string
  status: LeadStatus
  estimated_value: string
  notes: string
  lost_reason: string
  owner: string | null
  owner_detail: UserRef | null
  converted_customer: { id: string; code: string; name: string } | null
  converted_at: string | null
  created_at: string
}

export type Stage = 'prospecting' | 'proposal' | 'negotiation' | 'won' | 'lost'

export interface Opportunity {
  id: string
  name: string
  customer: string
  customer_name: string
  lead: string | null
  stage: Stage
  expected_value: string
  probability: number
  expected_close_date: string | null
  owner: string | null
  owner_detail: UserRef | null
  closed_at: string | null
  lost_reason: string
  notes: string
  created_at: string
}

export interface Activity {
  id: string
  activity_type: 'call' | 'email' | 'meeting' | 'note' | 'task'
  subject: string
  body: string
  due_at: string | null
  is_done: boolean
  related_type: 'customer' | 'lead' | 'opportunity'
  related_id: string
  owner: string | null
  owner_detail: UserRef | null
  created_at: string
}

export interface CustomerSummary {
  customer: Customer
  contacts: Contact[]
  open_pipeline: { count: number; value: string }
  won: { count: number; value: string }
  opportunities: Opportunity[]
  activities: Activity[]
}

/** Valid next statuses, mirroring the server's LEAD_TRANSITIONS. */
export const LEAD_NEXT: Record<LeadStatus, LeadStatus[]> = {
  new: ['contacted', 'qualified', 'lost'],
  contacted: ['qualified', 'lost', 'new'],
  qualified: ['contacted', 'lost'],
  lost: ['new'],
  converted: [],
}

export const OPEN_STAGES: Stage[] = ['prospecting', 'proposal', 'negotiation']
export const ACTIVITY_TYPES = ['call', 'email', 'meeting', 'note', 'task'] as const

export const crmKeys = {
  all: ['crm'] as const,
  customers: (f: Record<string, string | number>) => ['crm', 'customers', f] as const,
  summary: (id: string) => ['crm', 'customer', id] as const,
  leads: (f: Record<string, string | number>) => ['crm', 'leads', f] as const,
  opportunities: (f: Record<string, string | number>) => ['crm', 'opportunities', f] as const,
  activities: (f: Record<string, string | number>) => ['crm', 'activities', f] as const,
}

export const useCustomers = (f: Record<string, string | number>, enabled = true) =>
  useQuery({
    queryKey: crmKeys.customers(f),
    queryFn: () => api.get<Paginated<Customer>>('crm/customers/', { query: f }),
    enabled,
  })

export const useCustomerSummary = (id: string) =>
  useQuery({
    queryKey: crmKeys.summary(id),
    queryFn: () => api.get<CustomerSummary>(`crm/customers/${id}/summary/`),
  })

export const useLeads = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: crmKeys.leads(f),
    queryFn: () => api.get<Paginated<Lead>>('crm/leads/', { query: f }),
  })

export const useOpportunities = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: crmKeys.opportunities(f),
    queryFn: () => api.get<Paginated<Opportunity>>('crm/opportunities/', { query: f }),
  })

export const useActivities = (f: Record<string, string | number>) =>
  useQuery({
    queryKey: crmKeys.activities(f),
    queryFn: () => api.get<Paginated<Activity>>('crm/activities/', { query: f }),
  })
