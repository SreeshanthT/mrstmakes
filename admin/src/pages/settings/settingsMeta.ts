/**
 * How the panel shows each Owner setting from GET /settings/. The API owns the keys, kinds and limits;
 * this only adds a label, a group, a unit and a hint. A key missing here is still shown under "Other".
 */
export interface SettingMeta {
  label: string
  group: string
  unit?: string
  hint?: string
}

export const GROUPS = ['Costs', 'Pricing', 'Stock', 'Printing', 'Lithophane', 'Other'] as const

export const SETTING_META: Record<string, SettingMeta> = {
  electricity_rate_per_kwh: {
    label: 'Electricity rate',
    group: 'Costs',
    unit: '₹ per kWh',
    hint: 'Charged on every print hour. Running batches keep the rate they started with.',
  },
  packing_cost: {
    label: 'Packing cost',
    group: 'Costs',
    unit: '₹ per unit',
    hint: 'Added to every unit’s full cost.',
  },
  own_time_per_unit: { label: 'Own time', group: 'Costs', unit: '₹ per unit', hint: 'Your labour per unit, added to the cost.' },
  wear_per_unit: {
    label: 'Extra wear per unit',
    group: 'Costs',
    unit: '₹ per unit',
    hint: 'Optional flat extra. Printer wear is already charged per print hour from each printer’s figures.',
  },
  shipping_cost_per_unit: { label: 'Shipping cost', group: 'Costs', unit: '₹ per unit' },
  profit_pct: { label: 'Profit', group: 'Pricing', unit: '%', hint: 'Added on top of the full cost for suggested prices.' },
  price_ending: {
    label: 'Price ending',
    group: 'Pricing',
    unit: 'digit',
    hint: 'Suggested prices round up to a whole number ending in this digit (9 gives ₹149, ₹299).',
  },
  gst_on_fees_pct: { label: 'GST on channel fees', group: 'Pricing', unit: '%' },
  channel_stock_buffer: {
    label: 'Marketplace stock buffer',
    group: 'Stock',
    unit: 'units',
    hint: 'Units held back from the stock figures sent to marketplaces.',
  },
  spool_low_grams: {
    label: 'Low spool warning',
    group: 'Printing',
    unit: 'grams',
    hint: 'The dashboard and spool list flag spools with less filament than this.',
  },
  lithophane_return_window_days: {
    label: 'Photo keeping time',
    group: 'Lithophane',
    unit: 'days',
    hint: 'Customer photos are deleted this many days after delivery.',
  },
}

export function metaFor(key: string): SettingMeta {
  return SETTING_META[key] ?? { label: key, group: 'Other' }
}
