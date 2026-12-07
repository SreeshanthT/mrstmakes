import type { Address } from '../../api/types'

/** The customer fields the API may report errors on. */
export const CUSTOMER_FIELDS = ['name', 'phone', 'email', 'address_json', 'active']

/** The ship-to lines of a customer's address (docs/05 customer.address_json). */
export const ADDRESS: { key: keyof Address; label: string }[] = [
  { key: 'line1', label: 'Address line 1' },
  { key: 'line2', label: 'Address line 2' },
  { key: 'city', label: 'City' },
  { key: 'state', label: 'State' },
  { key: 'pincode', label: 'PIN code' },
]

/** Only the lines filled in are kept. */
export function cleanAddress(address: Address): Address {
  return Object.fromEntries(
    Object.entries(address)
      .map(([k, v]) => [k, (v ?? '').trim()])
      .filter(([, v]) => v),
  )
}
