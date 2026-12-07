import type { Component } from '../../api/types'

/** How a component's unit reads after its cost: "₹40 per metre". */
export const UNITS: Record<Component['unit'], string> = { pc: 'per piece', m: 'per metre', g: 'per gram' }
