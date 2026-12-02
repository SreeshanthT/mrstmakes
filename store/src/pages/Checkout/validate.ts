/** Checkout form checks, the same rules as the server (apps/store/serializers.py), so most mistakes are caught
 * before anything is sent. The server checks again and its field errors are shown the same way. */

export interface CheckoutValues {
  name: string
  phone: string
  email: string
  line1: string
  line2: string
  city: string
  state: string
  pin: string
  consent: boolean
}

export type CheckoutErrors = Partial<Record<keyof CheckoutValues, string>>

export const EMPTY: CheckoutValues = {
  name: '', phone: '', email: '', line1: '', line2: '', city: '', state: '', pin: '', consent: false,
}

export const STATES = [
  'Andaman and Nicobar Islands', 'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chandigarh',
  'Chhattisgarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi', 'Goa', 'Gujarat', 'Haryana',
  'Himachal Pradesh', 'Jammu and Kashmir', 'Jharkhand', 'Karnataka', 'Kerala', 'Ladakh', 'Lakshadweep',
  'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya', 'Mizoram', 'Nagaland', 'Odisha', 'Puducherry',
  'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura', 'Uttar Pradesh', 'Uttarakhand',
  'West Bengal',
]

/** The 10 digits of an Indian mobile number (+91, a leading 0, spaces and dashes dropped), or null. */
export function cleanPhone(raw: string): string | null {
  let digits = raw.replace(/[\s\-()]/g, '')
  digits = digits.replace(/^(\+?91|0)(?=\d{10}$)/, '')
  return /^[6-9]\d{9}$/.test(digits) ? digits : null
}

export function validate(v: CheckoutValues): CheckoutErrors {
  const errors: CheckoutErrors = {}
  if (!v.name.trim()) errors.name = 'Please enter your name.'
  if (!cleanPhone(v.phone)) errors.phone = 'Please enter a 10-digit Indian mobile number.'
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.email.trim())) errors.email = 'Please enter a valid email address.'
  if (!v.line1.trim()) errors.line1 = 'Please enter your address.'
  if (!v.city.trim()) errors.city = 'Please enter your city or town.'
  if (!v.state) errors.state = 'Please choose your state.'
  if (!/^[1-9]\d{5}$/.test(v.pin.trim())) errors.pin = 'Please enter a 6-digit PIN code.'
  if (!v.consent) errors.consent = 'Please agree so we can use your photo to make your lithophane.'
  return errors
}
