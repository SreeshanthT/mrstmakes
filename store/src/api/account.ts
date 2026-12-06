/** Customer accounts (docs/06 "/store/account/"; #337): sign in by an emailed code or a password. The session is an
 * HttpOnly cookie the API sets; the store only asks who is signed in. */
import { useEffect, useState } from 'react'
import { api } from './client'
import type { Address } from './orders'

export interface Account {
  email: string
  name: string
  phone: string
  has_password: boolean
}

export interface SavedAddress {
  id: number
  name: string
  phone: string
  is_default: boolean
  address: Address
}

export interface AccountOrder {
  order_no: string
  public_token: string
  placed_at: string
  status: string
  payment_status: string
  payment_mode?: string
  total: string
  items: { name: string; qty: number }[]
  shipments: { carrier: string; awb: string; status: string; shipped_at: string | null }[]
}

export interface AddressInput {
  name: string
  phone: string
  address: Address
  is_default?: boolean
}

type Answer = { account: Account | null }

export const account = {
  me: (signal?: AbortSignal) => api.get<Answer>('/store/account/', { signal }),
  sendCode: (email: string, turnstile_token: string) =>
    api.post<{ sent: boolean }>('/store/account/code/', { email, turnstile_token }),
  verify: (email: string, code: string) => api.post<Answer>('/store/account/verify/', { email, code }),
  login: (email: string, password: string) => api.post<Answer>('/store/account/login/', { email, password }),
  logout: () => api.post<Answer>('/store/account/logout/'),
  update: (body: { name?: string; phone?: string }) => api.patch<Answer>('/store/account/', body),
  setPassword: (body: { current_password?: string; new_password: string }) =>
    api.post<Answer>('/store/account/password/', body),
  addresses: (signal?: AbortSignal) => api.get<SavedAddress[]>('/store/account/addresses/', { signal }),
  addAddress: (body: AddressInput) => api.post<SavedAddress>('/store/account/addresses/', body),
  changeAddress: (id: number, body: Partial<AddressInput>) =>
    api.patch<SavedAddress>(`/store/account/addresses/${id}/`, body),
  removeAddress: (id: number) => api.delete<void>(`/store/account/addresses/${id}/`),
  orders: (signal?: AbortSignal) => api.get<AccountOrder[]>('/store/account/orders/', { signal }),
}

/** Who is signed in, shared by every component: undefined until the API answers, null when nobody. */
let current: Account | null | undefined
let asking: Promise<void> | null = null
// the last answer was a failure (the API down), not a real "signed out": the next page asks again
let unsure = false
const listeners = new Set<(a: Account | null | undefined) => void>()

const signInHooks: (() => void)[] = []

/** Run `hook` whenever a customer signs in in this browser (the cart moves into the account, #339). */
export function onSignIn(hook: () => void): void {
  signInHooks.push(hook)
}

export function setAccount(next: Account | null | undefined): void {
  unsure = false
  const signingIn = current === null && Boolean(next)
  current = next
  if (signingIn) for (const hook of signInHooks) hook()
  for (const listener of listeners) listener(next)
}

function ask(): void {
  asking ??= account.me()
    .then((answer) => setAccount(answer.account))
    .catch(() => {
      setAccount(null) // the API down: shown as signed out for now, asked again on the next page
      unsure = true
    })
    .finally(() => {
      asking = null
    })
}

/** The signed-in account (undefined while asking, null when signed out). */
export function useAccount(): Account | null | undefined {
  const [value, setValue] = useState(current)
  useEffect(() => {
    listeners.add(setValue)
    setValue(current)
    if (current === undefined || unsure) ask()
    return () => {
      listeners.delete(setValue)
    }
  }, [])
  return value
}
