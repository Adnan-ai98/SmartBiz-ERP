export interface User {
  id: string
  email: string
  full_name: string
  date_joined: string
  last_login: string | null
}

export interface Organization {
  id: string
  name: string
  slug: string
  legal_name: string
  tax_id: string
  base_currency: string
  locale: string
  timezone: string
  fiscal_year_start_month: number
  allow_negative_stock: boolean
  /** D11: supplier-bill price variances above this % (vs receipt cost) need approval. */
  price_variance_tolerance_percent: string
  email: string
  phone: string
  address_line1: string
  address_line2: string
  city: string
  region: string
  postal_code: string
  country: string
  document_prefixes: Record<string, string>
  status: 'active' | 'suspended'
  created_at: string
}

export interface RoleBrief {
  id: string
  name: string
  is_system: boolean
}

export interface MyMembership {
  id: string
  organization: Organization
  is_owner: boolean
  status: string
  roles: RoleBrief[]
  joined_at: string | null
}

export interface AuthResponse {
  access: string
  user: User
  organization_id?: string
}

export interface MyPermissions {
  organization_id: string
  is_owner: boolean
  permissions: string[]
}
