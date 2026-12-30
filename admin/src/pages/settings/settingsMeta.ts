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

export const GROUPS = ['Store products', 'Store payments', 'Costs', 'Pricing', 'Stock', 'Printing', 'Lithophane', 'Honeycomb', 'Other'] as const

export const SETTING_META: Record<string, SettingMeta> = {
  honeycomb_grams_lattice: {
    label: 'Estimate: grams per cm³ of lattice',
    group: 'Honeycomb',
    hint: 'Grams = lattice area × 2.5 mm × this + frame area × 3.5 mm × the frame factor. Fitted from real slices (slicer/README.md).',
  },
  honeycomb_grams_frame: {
    label: 'Estimate: frame factor',
    group: 'Honeycomb',
    hint: 'Fitted for the whole frame ring; frame area × 3.5 mm is only its scale, so this is not a density.',
  },
  honeycomb_minutes_a: { label: 'Estimate: base minutes (a)', group: 'Honeycomb', unit: 'minutes' },
  honeycomb_minutes_b: { label: 'Estimate: minutes per gram (b)', group: 'Honeycomb' },
  honeycomb_minutes_c: { label: 'Estimate: minutes per mm of wall (c)', group: 'Honeycomb' },
  honeycomb_ams_minutes: {
    label: 'Line art: AMS minutes per plate',
    group: 'Honeycomb',
    unit: 'minutes',
    hint: 'Added to two-colour pieces for the colour changes in the front layers, per plate (two-panel pieces have two).',
  },
  honeycomb_ams_purge_g: {
    label: 'Line art: AMS purge per plate',
    group: 'Honeycomb',
    unit: 'g',
    hint: 'Filament flushed and the prime tower of a two-colour piece.',
  },
  store_line_status: {
    label: 'Line art from a photo',
    group: 'Store products',
    hint: 'Researching: customers cannot order it from their photo. Its ready-made designs, orders already placed and your test slices carry on. The same for each product here.',
  },
  store_honeycomb_status: { label: 'Honeycomb (all black) from a photo', group: 'Store products' },
  store_duo_status: { label: 'Black & white from a photo', group: 'Store products' },
  store_lithophane_status: { label: 'Lithophane from a photo', group: 'Store products' },
  store_payment_mode: {
    label: 'How customers pay',
    group: 'Store payments',
    hint: 'Offline: the order is placed without payment and you collect it on WhatsApp or Instagram, then record it on the order. Razorpay: customers pay online at checkout (needs the Razorpay keys on the server).',
  },
  store_contact_whatsapp: {
    label: 'WhatsApp number',
    group: 'Store payments',
    hint: 'Shown to customers to arrange payment.',
  },
  store_contact_instagram: { label: 'Instagram handle', group: 'Store payments' },
  store_offline_unpaid_days: {
    label: 'Cancel unpaid offline orders after',
    group: 'Store payments',
    unit: 'days',
    hint: '0 never cancels them.',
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
  profit_pct: { label: 'Profit', group: 'Pricing', unit: '%', hint: 'Added on top of the full cost for suggested prices; never less than the minimum profit below.' },
  min_profit_per_unit: {
    label: 'Minimum profit',
    group: 'Pricing',
    unit: '₹ per unit',
    hint: 'Profit is at least this much per unit, whatever the percentage gives. 0 turns it off.',
  },
  price_ending: {
    label: 'Price ending',
    group: 'Pricing',
    unit: 'digit',
    hint: 'Suggested prices round up to a whole number ending in this digit (9 gives ₹149, ₹299).',
  },
  gst_on_fees_pct: { label: 'GST on channel fees', group: 'Pricing', unit: '%' },
  store_gst_pct: {
    label: 'GST in store prices',
    group: 'Pricing',
    unit: '%',
    hint: 'Included in own-store prices. Keep 0 until a GSTIN is registered.',
  },
  channel_stock_buffer: {
    label: 'Marketplace stock buffer',
    group: 'Stock',
    unit: 'units',
    hint: 'Units held back from the stock figures sent to marketplaces.',
  },
  production_batch_mode: {
    label: 'Batches for made-to-order items',
    group: 'Printing',
    hint: 'Automatic: when an order is confirmed, its lithophanes (once approved) and honeycomb pieces (once built) go into a planned print batch by themselves, one per order line. Manual: you plan them from the order or the New batch page. Changing this affects only what comes next.',
  },
  spool_low_grams: {
    label: 'Low spool warning',
    group: 'Printing',
    unit: 'grams',
    hint: 'The dashboard and spool list flag spools with less filament than this.',
  },
  store_pricing_printer: {
    label: 'Printer for store quotes',
    group: 'Pricing',
    unit: 'printer id',
    hint: 'Its watts and wear price store quotes. 0 means not set, and the store cannot quote.',
  },
  lithophane_cost_per_kg: { label: 'Lithophane filament price', group: 'Lithophane', unit: '₹ per kg', hint: 'Used for store quotes.' },
  lithophane_density: { label: 'Filament density', group: 'Lithophane', unit: 'g per cm³', hint: 'For the instant estimate.' },
  lithophane_flow_factor: {
    label: 'Estimate: flow factor',
    group: 'Lithophane',
    hint: 'Grams = volume × density × this. Fitted from real slices (slicer/README.md).',
  },
  lithophane_minutes_a: { label: 'Estimate: base minutes (a)', group: 'Lithophane', unit: 'minutes' },
  lithophane_minutes_b: { label: 'Estimate: minutes per gram (b)', group: 'Lithophane' },
  lithophane_minutes_c: { label: 'Estimate: minutes per layer (c)', group: 'Lithophane' },
  lithophane_minutes_d: {
    label: 'Estimate: minutes per mm of detail (d)',
    group: 'Lithophane',
    hint: 'Minutes = a + b × grams + c × layers + d × detail. Refit with slicer/calibrate.py after a profile change.',
  },
  lithophane_turnaround_days: {
    label: 'Lithophane turnaround',
    group: 'Lithophane',
    unit: 'days',
    hint: 'Days from payment to dispatch, shown to store customers.',
  },
  design_print_days: {
    label: 'Ready-made design print time',
    group: 'Stock',
    unit: 'days',
    hint: 'A ready-made design out of stock is printed to order: the store says it ships within this many days.',
  },
  lithophane_layer_mm: { label: 'Lithophane layer height', group: 'Lithophane', unit: 'mm' },
  lithophane_return_window_days: {
    label: 'Photo keeping time',
    group: 'Lithophane',
    unit: 'days',
    hint: 'Customer photos are deleted this many days after delivery.',
  },
}

/** Labels for choice values; unknown values show as they are. */
export const CHOICE_LABELS: Record<string, string> = {
  offline: 'Offline (WhatsApp / Instagram)',
  razorpay: 'Online (Razorpay)',
  auto: 'Automatic',
  manual: 'Manual',
  on_sale: 'On sale',
  researching: 'Researching (hidden)',
}

export function metaFor(key: string): SettingMeta {
  return SETTING_META[key] ?? { label: key, group: 'Other' }
}
