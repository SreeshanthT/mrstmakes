export type Role = 'Owner' | 'Production' | 'Packing' | 'Support'

/** Roles that can use the production panel. Packing and Support screens come later. */
export const PANEL_ROLES: readonly Role[] = ['Owner', 'Production']

export function canUsePanel(role: Role | null): boolean {
  return role !== null && PANEL_ROLES.includes(role)
}

/** Cost figures (printer cost, batch cost, unit cost) are Owner-only, as in the API. */
export function canSeeCosts(role: Role | null): boolean {
  return role === 'Owner'
}
