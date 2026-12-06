/**
 * Lists and sensible proposals for organization settings, taken from the
 * browser's own Intl data. Nothing country-specific is hard-coded: a user in
 * Karachi gets PKR / Asia/Karachi proposed, a user in Berlin gets EUR /
 * Europe/Berlin, and anyone can pick something else.
 */

type IntlWithSupported = typeof Intl & { supportedValuesOf?: (key: string) => string[] }

export function currencyOptions(): string[] {
  const fn = (Intl as IntlWithSupported).supportedValuesOf
  return fn ? fn('currency') : ['EUR', 'GBP', 'PKR', 'USD']
}

export function timezoneOptions(): string[] {
  const fn = (Intl as IntlWithSupported).supportedValuesOf
  const list = fn ? fn('timeZone') : []
  return list.includes('UTC') ? list : ['UTC', ...list]
}

export function browserLocale(): string {
  return navigator.language || 'en'
}

export function browserTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
}

// Region -> currency for the proposal only. Covers regions whose currency
// cannot be guessed from the locale alone; the user can always change it.
const REGION_CURRENCY: Record<string, string> = {
  PK: 'PKR',
  US: 'USD',
  GB: 'GBP',
  IN: 'INR',
  AE: 'AED',
  SA: 'SAR',
  CA: 'CAD',
  AU: 'AUD',
  JP: 'JPY',
  CN: 'CNY',
  BD: 'BDT',
  TR: 'TRY',
  ZA: 'ZAR',
  NG: 'NGN',
  EG: 'EGP',
  BR: 'BRL',
  MX: 'MXN',
  CH: 'CHF',
  SE: 'SEK',
  NO: 'NOK',
  DK: 'DKK',
  PL: 'PLN',
  SG: 'SGD',
  MY: 'MYR',
  ID: 'IDR',
  KE: 'KES',
  NZ: 'NZD',
  QA: 'QAR',
  KW: 'KWD',
  OM: 'OMR',
  BH: 'BHD',
  DE: 'EUR',
  FR: 'EUR',
  IT: 'EUR',
  ES: 'EUR',
  NL: 'EUR',
  IE: 'EUR',
  AT: 'EUR',
  BE: 'EUR',
  PT: 'EUR',
  FI: 'EUR',
  GR: 'EUR',
}

export function proposedCurrency(locale = browserLocale()): string {
  try {
    const region = new Intl.Locale(locale).maximize().region
    if (region && REGION_CURRENCY[region]) return REGION_CURRENCY[region]
  } catch {
    /* fall through */
  }
  return 'USD'
}

export const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
]
