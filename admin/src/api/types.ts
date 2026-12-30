/** Shapes returned by the Ops core API. Decimals arrive as strings and are sent back as strings. */

export type PrinterStatus = 'free' | 'busy' | 'maintenance'

export type LiveState = 'idle' | 'preparing' | 'printing' | 'paused' | 'finished' | 'failed' | 'unknown'

/** The printer's latest report through the shop bridge (GET /printers/ `live`). */
export interface LiveStatus {
  /** a report came within the last minute */
  online: boolean
  last_seen: string
  reported_at: string
  state: LiveState
  job_name: string
  job_file: string
  progress_pct: number | null
  layer: number | null
  total_layers: number | null
  remaining_min: number | null
  nozzle_temp: string | null
  bed_temp: string | null
  error_code: string
  estimate_minutes: number | null
  estimate_grams: Record<string, string>
}

export interface Printer {
  id: number
  code: string
  name: string
  model: string
  serial_no: string
  status: PrinterStatus
  avg_watts: number
  active: boolean
  /** "bambu_lan": read live by the printer bridge */
  connection?: 'none' | 'bambu_lan'
  host?: string
  /** the LAN access code itself is never sent to the panel */
  access_code_set?: boolean
  live?: LiveStatus | null
  /** the batch this printer prints for (P1.8), or null */
  assignment?: { batch: number; batch_no: string } | null
  // Owner only (the API leaves these out for other roles)
  purchase_cost?: string
  resale_value?: string
  parts_budget?: string
  life_hours?: number
}

export interface Spool {
  id: number
  material: string
  colour: string
  brand: string
  grams_initial: string
  grams_left: string
  /** only with core.view_costs */
  cost_per_kg?: string
  opened_at: string | null
}

/** GET /components/: a bought part and its cost per unit (#317). */
export interface Component {
  id: number
  name: string
  unit: 'pc' | 'm' | 'g'
  /** only with core.view_costs */
  unit_cost?: string
  notes: string
  active: boolean
}

export interface LowSpool {
  spool: number
  material: string
  colour: string
  grams_left: string
}

export interface PrintingNow {
  id: number
  batch: string
  printer: string
  product: string
  qty: number
  started_at: string | null
}

export interface LowStock {
  product: string
  name: string
  available: number
  reorder_level: number
  print_more: number
  /** Owner only */
  unit_cost?: string | null
}

export interface RejectRate {
  printer: string
  batches: number
  good: number
  rejected: number
  reject_pct: string
}

export interface LedgerCheck {
  at: string | null
  /** lots whose cached stock does not match the ledger */
  count: number
  mismatch: boolean
}

/** A made-to-order order being made, with the print batches of its units (#374). */
export interface OrderInProduction {
  id: number
  order_no: string
  /** null without the orders permission */
  customer: string | null
  status: string
  placed_at: string
  /** days since the order was placed */
  days: number
  batches: { id: number; batch_no: string; product: string; units: number; status: BatchStatus; has_printer: boolean }[]
  /** units ready for a plate that are on no open batch (never planned, or a reprint) */
  not_in_batch: number
  /** units not ready yet: a lithophane waiting for its photo or approval, a piece waiting for its build */
  preparing: number
}

/** GET /dashboard/: each section is present only for the roles that see it. */
export interface Dashboard {
  role: string
  printing_now?: PrintingNow[]
  printers?: { printer: string; status: PrinterStatus }[]
  orders_by_status?: Record<string, number>
  ready_to_pack?: number
  low_stock?: LowStock[]
  low_spools?: LowSpool[]
  reject_rate?: RejectRate[]
  stock_value?: string
  ledger?: LedgerCheck | null
  /** #354: the period's sales (sales.view_salesorder) */
  sales?: SalesInsight
  /** stocked products to act on (inventory.view_stocklot) */
  stock?: { out_of_stock: InsightList; never_stocked: InsightList; not_selling: InsightList }
  /** the period's margin and waste (core.view_costs) */
  margin?: MarginInsight
  /** orders and made units waiting (sales.view_salesorder; units by their view permissions) */
  pending?: {
    /** website orders paid online, not paid yet */
    unpaid: { count: number; oldest: string | null }
    /** website orders paid offline: staff collect the money and Record payment */
    to_collect: { count: number; oldest: string | null }
    /** paid or staff-entered, to confirm */
    to_confirm: { count: number; oldest: string | null }
    lithophane_units?: Record<string, number>
    honeycomb_units?: Record<string, number>
  }
  /** #374: made-to-order orders being made, oldest first (production.view_printbatch) */
  orders_in_production?: { count: number; orders: OrderInProduction[] }
}

export interface SalesTotals {
  orders: number
  units: number
  revenue: string
}

export interface SalesDay {
  date: string
  orders: number
  revenue: string
}

/** GET /dashboard/ `sales` (#354): orders that went ahead, by IST day. */
export interface SalesInsight {
  days: number
  from: string
  to: string
  today: SalesTotals
  period: SalesTotals
  previous: SalesTotals
  daily: SalesDay[]
  by_channel: { channel: string; orders: number; revenue: string }[]
  by_kind: { kind: string; units: number; value: string }[]
  top_products: { product: number; sku: string; name: string; units: number; value: string }[]
}

export interface InsightProduct {
  product: number
  sku: string
  name: string
  available: number
  in_shop: boolean
}

export interface InsightList {
  count: number
  rows: InsightProduct[]
}

export interface MarginInsight {
  value: string
  costed_value: string
  cost: string
  gross_margin: string
  margin_pct: string | null
  costed_pct: string | null
  waste: string
  waste_share_pct: string | null
}

/** in_progress and closed: a batch printed in runs on its assigned printers (P1.8) */
export type BatchStatus = 'planned' | 'in_progress' | 'closed' | 'cancelled'

export interface BatchSummaryRow {
  part: number | null
  name: string
  qty_per_product: number
  needed: number
  printed: number
  good: number
  rejected: number
  awaiting_qc: number
  in_part_stock: number
  to_print: number
}

/** GET /batches/{id}/summary/ */
export interface BatchSummaryData {
  batch: number
  target: number
  parts: BatchSummaryRow[]
  complete_products: number
  complete_with_part_stock: number
}

/** One audit log row (GET /audit/, #353). */
export interface AuditEntry {
  id: number
  occurred_at: string
  /** the username, or null for a system job */
  actor: string | null
  action: 'create' | 'update' | 'delete' | 'login' | 'adjust_stock'
  table: string
  row: string
  before: Record<string, unknown>
  after: Record<string, unknown>
}

/** A product's stock (GET /stock/, #350). */
export interface StockRow {
  product: number
  sku: string
  name: string
  tracking_level: 'batch' | 'unit'
  on_hand: number
  reserved: number
  available: number
  reorder_level: number
  /** lots with units on hand */
  lots: number
  /** available is under the reorder level (the dashboard's rule) */
  low: boolean
  /** on hand at each lot's unit cost; only with core.view_costs */
  value?: string
}

/** A stock lot as the stock screen reads it (GET /lots/, #350). */
export interface StockLot {
  id: number
  product: number
  sku: string
  product_name: string
  batch: number | null
  batch_no: string | null
  on_hand: number
  reserved: number
  available: number
  location: string
  /** only with core.view_costs */
  unit_cost?: string
  created_at: string
}

/** One row of a lot's ledger (GET /lots/{id}/movements/). */
export interface Movement {
  id: number
  lot: number
  movement_type: 'batch_in' | 'reserve' | 'release' | 'ship_out' | 'return_in' | 'adjust'
  /** signed for adjust, positive for the rest */
  qty: number
  order_item: number | null
  order_id: number | null
  order_no: string | null
  reason: string
  actor: number | null
  actor_name: string | null
  occurred_at: string
}

/** Good parts left over from a closed batch (GET /part-stock/). */
export interface PartLot {
  id: number
  part: number
  part_name: string
  product: number
  /** the product's SKU (#350) */
  sku: string
  batch: number | null
  batch_no: string | null
  on_hand: number
  /** only with core.view_costs */
  unit_cost?: string
  created_at: string
}

export interface WasteRow {
  product: number
  sku: string
  part: number | null
  name: string
  unmatched: boolean
  rejected: number
  rejected_cost: string
  skipped: number
  skipped_cost: string
  scrapped: number
  scrapped_cost: string
  total: string
}

/** GET /reports/waste/ */
export interface WasteReport {
  from: string
  to: string
  total: string
  print_cost: string
  share_pct: string
  parts: WasteRow[]
  failed_runs: { product: number; sku: string; failed_runs: number; failed_cost: string }[]
}

export interface RunLine {
  id: number
  part: number | null
  part_name: string | null
  implicit: boolean
  object_name: string
  qty_printed: number
  qty_skipped: number
  qty_good: number
  qty_rejected: number
  /** only with core.view_costs */
  cost?: string
  unit_cost?: string
}

/** One print of a batch printed in runs (docs/05 print_run). */
export interface Run {
  id: number
  batch: number
  printer: number
  status: 'printing' | 'needs_review' | 'printed' | 'qc_done' | 'cancelled'
  outcome: '' | 'finished' | 'failed' | 'stopped'
  started_at: string
  ended_at: string | null
  job_name: string
  job_file: string
  objects: { id: string; name: string; skipped?: boolean }[]
  printer_report: (PrinterReport & { unknown_objects?: string[] }) | Record<string, never>
  finished_by: '' | 'manual' | 'printer'
  lines: RunLine[]
  usages: { spool: number; grams_used: string }[]
  // only with core.view_costs
  filament_cost?: string
  electricity_cost?: string
  wear_cost?: string
}

export interface Assignment {
  printer: number
  printer_code: string
  slot_spools: Record<string, number>
  assigned_at: string
}

export interface Batch {
  id: number
  batch_no: string
  product: number
  qty_planned: number
  qty_good: number
  qty_rejected: number
  status: BatchStatus
  started_at: string | null
  ended_at: string | null
  /** unit codes of the lithophanes on this plate */
  lithophane_units: string[]
  /** unit codes of the honeycomb pieces on this plate (sent by the server; older fixtures leave it out) */
  honeycomb_units?: string[]
  assignments?: Assignment[]
  runs?: Run[]
}

/** What the printer said when a run's job ended. */
export interface PrinterReport {
  ended_at: string
  state: 'finished' | 'failed' | 'stopped'
  progress_pct: number
  grams: Record<string, string>
  hours: string
  estimate_minutes: number | null
  pending_reason?: 'no_estimate' | 'no_filament_used' | 'spools_not_matched' | 'spool_too_low' | string
}

export interface Product {
  id: number
  sku: string
  name: string
  category: string
  /** batch: printed in batches into stock; unit: made to order (lithophanes) */
  tracking_level: 'batch' | 'unit'
  base_price: string
  reorder_level: number
  active: boolean
  /** a ready-made lithophane design (P2.6) and its store fields */
  is_design?: boolean
  store_published?: boolean
  store_description?: string
  /** a short-lived link to the artwork; null without one */
  design_image_url?: string | null
  /** on the store home page's "Trending" row (only while on sale), and the position there (low first) */
  store_featured?: boolean
  store_sort?: number
  /** the store details and print configuration (#335) */
  images?: { id: number; url: string; alt: string; sort_order: number }[]
  specs?: { label: string; value: string }[]
  process_profile?: number | null
  filament_profile?: number | null
  filament_material?: string
  filament_colour?: string
  units_per_plate?: number
  weight_g?: string
  print_minutes?: number
  /** 5-minute links */
  stl_url?: string | null
  sliced_3mf_url?: string | null
  /** what one unit would sell for from its print configuration; only with core.view_costs */
  estimated_price?: string | null
  /** the shop (#338): the Owner's price on the store (GST included) and whether it is listed */
  store_price?: string | null
  shop_published?: boolean
  /** the Website's suggested price, GST included; only with core.view_costs */
  suggested_store_price?: { price: string; from: 'batch' | 'estimate' } | null
  /** why it cannot be listed yet, or null */
  shop_problem?: string | null
}

/** GET /products/designs/: a design for the Ready-made designs list. */
export interface DesignRow extends Product {
  /** sizes it is ready to sell at */
  ready_sizes: number
  /** its lowest price at those sizes; null when none */
  from_price: string | null
}

/** GET /products/{id}/design-slices/: a design at one size. Grams and minutes only with core.view_costs. */
export interface DesignSlice {
  id: number
  size: { id: number; name: string; active: boolean }
  status: 'slicing' | 'ready' | 'failed'
  suggested_price: string | null
  price_override: string | null
  price: string | null
  grams?: string | null
  minutes?: number | null
  sliced_3mf_url: string | null
  failure_reason: string
  updated_at: string
  /** the design printed ahead at this size (#362), or null until made */
  stock?: DesignStockRef | null
}

/** The latest staff test slice of a size (the bundled sample photo through the quote pipeline). */
export interface SizeTest {
  token: string
  status: 'slicing' | 'ready' | 'failed' | 'expired'
  est_price: string | null
  final_grams: string | null
  final_minutes: number | null
  final_price: string | null
  /** a 5-minute link to the sliced .3mf */
  sliced_3mf_url: string | null
  failure_reason: string
  created_at: string
  /** only with core.view_costs */
  price_steps?: Record<string, string> | null
  /** the slicer profile versions it was sliced with */
  slice_profiles?: SliceProfileUsed[]
  /** the test slice before it, for a before/after comparison */
  previous?: PreviousTest | null
}

export interface SliceProfileUsed {
  kind: ProfileKind
  profile: number
  name: string
  number: number
}

export interface PreviousTest {
  status: SizeTest['status']
  final_grams: string | null
  final_minutes: number | null
  final_price: string | null
  slice_profiles: SliceProfileUsed[]
  created_at: string
}

export type ProfileKind = 'machine' | 'process' | 'filament'
/** a slice record's kinds: the white part of line art has its own filament (#309) */
export type SlicedKind = ProfileKind | 'filament_white'
/** A slicer value as the slicer stores it: text, or a list of text for per-extruder settings. */
export type SlicerValue = string | string[]

export interface SlicerVersion {
  id: number
  number: number
  overrides: Record<string, SlicerValue>
  note: string
  created_by: string | null
  created_at: string
}

/** A versioned slicer preset (GET /slicer-profiles/). */
export interface SlicerProfile {
  id: number
  name: string
  kind: ProfileKind
  base_preset: string
  active: boolean
  current: SlicerVersion | null
  updated_at: string
}

/** A common setting the panel shows as its own input (GET /slicer-profiles/fields/). */
export interface CuratedField {
  label: string
  type: 'number' | 'int' | 'percent' | 'choice' | 'bool'
  min?: number
  max?: number
  unit?: string
  choices?: string[]
  percent_ok?: boolean
}

export interface ProfileFields {
  curated: Record<ProfileKind, Record<string, CuratedField>>
  base_presets: { file: string; kind: ProfileKind; name: string }[]
}

/** The default profile per product type: a profile id, or null when none is chosen. */
export type ProfileDefaults = Record<
  | 'slicer_machine_profile'
  | 'lithophane_process_profile'
  | 'lithophane_filament_profile'
  | 'honeycomb_process_profile'
  | 'honeycomb_filament_profile'
  | 'honeycomb_white_filament_profile',
  number | null
>

export interface SlicerImport {
  id: number
  name: string
  kind: ProfileKind
  status: 'pending' | 'done' | 'failed'
  failure_reason: string
  dropped_keys: { key: string; reason: string }[]
  profile: number | null
  created_at: string
}

/** A flat lithophane size the store offers (GET /lithophane-sizes/). Decimals come as strings. */
export interface LithophaneSize {
  id: number
  name: string
  width_mm: string
  height_mm: string
  orientation: 'portrait' | 'landscape' | 'square'
  min_thickness_mm: string
  max_thickness_mm: string
  border_mm: string
  addon_name: string
  /** the bill of materials' bought parts; only with core.view_costs */
  components_cost?: string | null
  /** a unit-tracked lithophane product */
  product: number
  product_sku: string
  active: boolean
  sort_order: number
  /** sold from a customer's photo now (#385); false while it is researched */
  on_sale?: boolean
  /** a slicer profile for this size instead of the lithophane default */
  process_profile?: number | null
  filament_profile?: number | null
  last_test?: SizeTest | null
}

export interface TariffSlot {
  start: string
  end: string
  rate_per_kwh: string
}

/** An electricity tariff (GET /settings/tariffs/). */
export interface Tariff {
  id: number
  effective_from: string
  note: string
  slots: TariffSlot[]
  in_force: boolean
  created_at: string
}

export interface PartAlias {
  id: number
  part: number
  alias: string
  created_at: string
}

/** One part of a product made of pieces (docs/05 product_part). */
export interface ProductPart {
  id: number
  product: number
  name: string
  qty_per_product: number
  weight_g: string
  active: boolean
  aliases: PartAlias[]
}

export type LithophaneStatus = 'awaiting_photo' | 'preview_sent' | 'approved' | 'printing' | 'qc_done' | 'rejected'

/** A row of GET /lithophane/. Storage keys are never sent; the detail has short-lived links. */
export interface LithophaneUnit {
  id: number
  unit_code: string
  order: number
  order_no: string
  order_item?: number
  product: number
  status: LithophaneStatus
  size: string
  consent_at?: string | null
  approved_at: string | null
  batch: number | null
  batch_no?: string | null
  batch_status?: BatchStatus | null
  has_photo?: boolean
  has_preview?: boolean
  /** set when the photo was deleted after the return window (docs/05) */
  photo_deleted_at?: string | null
  /** the website (a paid quote, approved already) or WhatsApp (staff upload the photo) */
  source?: 'store' | 'whatsapp'
  /** how the customer set it up on the website; empty for WhatsApp */
  params?: { crop?: number[]; brightness?: number; contrast?: number }
  created_at?: string
}

/** GET /lithophane/{id}/; the photo and preview actions add `upload_url` to PUT the file to. */
export interface LithophaneUnitDetail extends LithophaneUnit {
  photo_url: string | null
  preview_url: string | null
  upload_url?: string
  /** a short-lived link to the sliced print file of a web unit, while it exists (it goes with the photo) */
  sliced_3mf_url?: string | null
  /** the thickness the web model was built with, recorded when it was sliced; null for WhatsApp units */
  thickness?: { min_mm: string; max_mm: string; border_mm: string } | null
}

/** GET /batches/{id}/cost/ (Owner only) */
export interface BatchCost {
  filament_cost: string
  electricity_cost: string
  wear_cost: string
  batch_cost: string
  cost_per_good_unit: string | null
  // a batch printed in runs (P1.8)
  waste?: string | null
  product_cost?: string | null
  waste_per_product?: string | null
  complete_products?: number
}

export interface Lot {
  id: number
  product: number
  batch: number
  on_hand: number
  reserved: number
  available: number
  location: string
  /** Owner only */
  unit_cost?: string
  created_at: string
}

/** One row of GET /settings/ (the Owner's rates and rules). Values are strings, as stored. */
export interface SettingRow {
  value: string
  default: string
  kind: 'decimal' | 'integer' | 'precise' | 'choice' | 'text'
  /** numbers only */
  min?: string
  max?: string
  /** choice settings only */
  choices?: string[]
  /** text settings only */
  max_length?: number
  format?: string
  updated_at: string | null
  updated_by: string | null
}

/** GET and PATCH /settings/: every Owner-editable key. */
export type Settings = Record<string, SettingRow>

/** GET /users/: a staff login. `role` is "Owner" for a superuser, else the user's group. */
export interface StaffUser {
  id: number
  username: string
  first_name: string
  last_name: string
  email: string
  role: string | null
  is_active: boolean
  is_superuser: boolean
  last_login: string | null
  date_joined: string
}

/** GET /roles/: a role (group), its active users and the permissions it gives. */
export interface RoleRow {
  id: number
  name: string
  users: number
  permissions: string[]
}

export type OrderStatus =
  | 'new' | 'confirmed' | 'in_production' | 'ready' | 'shipped' | 'delivered' | 'cancelled' | 'returned'
export type PaymentStatus = 'pending' | 'paid' | 'refunded' | 'cod'

/** A sales channel (GET /channels/). */
export interface Channel {
  id: number
  code: string
  kind: 'marketplace' | 'store' | 'whatsapp'
  commission_pct: string
  active: boolean
}

/** The shipping address the panel writes (docs/05 customer.address_json). */
export interface Address {
  line1?: string
  line2?: string
  city?: string
  state?: string
  pincode?: string
}

export interface Customer {
  id: number
  name: string
  phone: string
  email: string
  address_json: Address
  source_channel: number | null
  active: boolean
  /** a store customer account's (#337); never which account */
  has_account?: boolean
  /** how many orders and the newest one's time (#352) */
  orders_count?: number
  last_order_at?: string | null
}

/** A row of GET /orders/. */
export interface Order {
  id: number
  order_no: string
  channel: number
  channel_code: string
  channel_order_ref: string
  customer: number
  customer_name: string
  /** the customer ordered from a store account (#337) */
  customer_has_account?: boolean
  status: OrderStatus
  subtotal: string
  shipping_fee: string
  gst_amount: string
  total: string
  payment_status: PaymentStatus
  /** website orders: how it is to be paid, fixed when placed ("" for other channels) */
  payment_mode?: '' | 'offline' | 'razorpay'
  /** how it was paid: razorpay, or upi/bank/cash/other when recorded by staff ("" while unpaid) */
  payment_method?: string
  placed_at: string
  created_at: string
  updated_at: string
}

/** A made-to-order line's print (#334): what was sliced for it; the price steps and the price it sold at only
 * with core.view_costs. */
export interface OrderItemPrint {
  kind: 'lithophane' | 'honeycomb'
  size: string
  style: 'honeycomb' | 'duo' | 'line' | null
  grams: string
  minutes: number
  panels: number
  profiles: { kind: string; profile: number; name: string; number: number }[]
  price_steps?: Record<string, string> | null
  sold_at?: string
}

export interface OrderItem {
  id: number
  product: number
  sku: string
  /** the product's name, and whether packing picks it from stock (#341) */
  name: string
  from_stock: boolean
  qty: number
  unit_price: string
  gst_rate: string
  unit_cost: string | null
  /** made-to-order lines only (#334) */
  print?: OrderItemPrint | null
}

export interface ShipmentSummary {
  id: number
  awb: string
  carrier: string
  status: string
  shipped_at: string | null
  delivered_at: string | null
}

/** A shipment in the list (GET /shipments/, #351). */
export interface Shipment extends ShipmentSummary {
  order: number
  order_no: string
  created_at: string
  updated_at: string
}

/** One order line on a shipment: what shipped from stock and what may still go back (#351). */
export interface ShipmentItem {
  order_item: number
  sku: string
  name: string
  qty: number
  from_stock: boolean
  shipped: number
  restockable: number
}

/** GET /shipments/{id}/ (and the answer to return and restock). */
export interface ShipmentDetail extends Shipment {
  /** a short-lived download link, or null when the carrier gave no label */
  label_url: string | null
  events: { id: number; status: string; location: string; occurred_at: string }[]
  order_status: OrderStatus
  items: ShipmentItem[]
}

/** GET /orders/{id}/ */
export interface OrderDetail extends Order {
  /** online payment (website): Razorpay's order id and payment id, and when it was paid */
  payment_ref?: string
  payment_id?: string
  paid_at?: string | null
  items: OrderItem[]
  shipments: ShipmentSummary[]
  /** only in the answer to POST /orders/{id}/record-payment/ */
  payment_result?: 'confirmed' | 'paid' | 'paid_not_confirmed'
}

/** One line of a 409 insufficient_stock answer to POST /orders/{id}/confirm/. */
export interface Shortfall {
  order_item_id: number
  product_id: number
  sku: string
  requested: number
  available: number
  shortfall: number
}

/** One offered orientation of a honeycomb frame (GET /honeycomb/frame-sizes/), for drawing it. */
export interface FrameOrientation {
  orient: 'portrait' | 'landscape'
  /** printed outer size [width, height] in mm */
  outer_mm: [number, number]
  panels: 1 | 2
  split: 'h' | 'v'
  origin: [number, number]
  art_poly: [number, number][]
  outer_poly: [number, number][]
}

/** The latest test slice of a frame size (only on GET /honeycomb/frame-sizes/{id}/). */
export interface FrameSizeTest {
  token: string
  status: 'awaiting_upload' | 'preparing' | 'ready' | 'pricing' | 'priced' | 'failed' | 'ordered' | 'expired'
  orient: string | null
  est_price: string | null
  final_price: string | null
  final_minutes: number | null
  final_grams: string | null
  slice_profiles: { kind: SlicedKind; name: string; number: number }[]
  /** a 5-minute link to the parts zip */
  zip_url: string | null
  failure_reason: string
  created_at: string
}

export type FrameShape = 'rect' | 'hexagon' | 'circle'

/** The honeycomb product a frame belongs to (#327): each is sold on its own store page. */
export type FrameStyle = 'honeycomb' | 'duo' | 'line'

/** A honeycomb frame size (docs/06 "/honeycomb/frame-sizes/"). */
export interface FrameSize {
  id: number
  name: string
  style: FrameStyle
  shape: FrameShape
  art_width_mm: string
  art_height_mm: string
  frame_width_mm: string
  allow_portrait: boolean
  allow_landscape: boolean
  addon_name: string
  /** the bill of materials' bought parts; only with core.view_costs */
  components_cost?: string | null
  /** a unit-tracked honeycomb product */
  product: number
  product_sku: string
  process_profile: number | null
  filament_profile: number | null
  /** line art (#309): the white part's filament; null = the honeycomb white default */
  white_filament_profile: number | null
  /** the desk stands that fit it (#336): a stocked accessory product per orientation, or null */
  stand_portrait: number | null
  stand_landscape: number | null
  stands: { orient: 'portrait' | 'landscape'; product: number; sku: string; name: string; has_stl: boolean }[]
  active: boolean
  sort_order: number
  orientations: FrameOrientation[]
  /** why the A1 cannot print it, or null */
  problem: string | null
  /** why the store does not offer it (the printer, or a two-colour frame without a white filament), or null */
  offer_problem: string | null
  /** its product is sold from a customer's photo now (#385); false while it is researched */
  on_sale?: boolean
  last_test?: FrameSizeTest | null
}

export type HoneycombStatus = 'awaiting_build' | 'built' | 'printing' | 'done' | 'cancelled'

/** A honeycomb piece to print (GET /honeycomb/units/). */
export interface HoneycombUnit {
  id: number
  unit_code: string
  status: HoneycombStatus
  legacy_number: string | null
  order: { id: number; order_no: string; status: string }
  order_item?: number
  product?: number
  /** the print batch it is (or was last) in */
  batch?: { id: number; batch_no: string; status: BatchStatus } | null
  frame: { name: string; shape: string | null; orient: string | null; outer_mm: [number, number] | null }
  /** a 5-minute link to the client preview */
  thumb_url: string | null
  photo_deleted_at: string | null
  created_at: string
}

export interface HoneycombPartStats {
  watertight: boolean
  volume_cm3: number
  grams_pla: number
  bbox_mm: number[]
}

/** GET /honeycomb/units/{id}/ */
export interface HoneycombUnitDetail extends HoneycombUnit {
  settings: Record<string, unknown>
  frame_spec: Record<string, unknown>
  build_stats: {
    cells?: number
    keyholes?: number
    keyhole_spacing_mm?: number | null
    /** the desk stand's length and depth in mm: an all-black honeycomb stands on a desk (#326) */
    stand_mm?: [number, number] | null
    parts?: Record<string, HoneycombPartStats>
    error?: string
    /** when the worker last built it, or failed to (ISO time) */
    built_at?: string
    failed_at?: string
  }
  slice_profiles: { kind: SlicedKind; name: string; number: number }[]
  /** 5-minute links; null when missing or deleted */
  files: {
    photo: string | null
    prepared: string | null
    client_preview: string | null
    final_preview: string | null
    zip: string | null
    sliced: { part: string; url: string | null }[]
  }
}

/** GET /honeycomb/designs/: a ready-made honeycomb design (#298). Links last 5 minutes; keys never appear. */
export interface HoneycombDesign {
  id: number
  name: string
  description: string
  orient: 'portrait' | 'landscape'
  /** the engine settings; `style` "line" is two-colour line art (#311) with `lines`, `weight` and `mesh`; "duo" is
   * black & white (#329) with `dark`; else the all-black honeycomb (#341) */
  settings: Record<string, number | string>
  status: 'no_art' | 'preparing' | 'ready' | 'failed'
  failure_reason: string
  published: boolean
  featured: boolean
  /** 1, 2, ... first; 0 = no position */
  sort: number
  active: boolean
  art_url: string | null
  prepared_url: string | null
  created_at: string
  updated_at: string
}

/** GET /honeycomb/designs/{id}/prices/: the design at one frame. */
export interface HoneycombDesignPrice {
  frame: { id: number; name: string; shape: string; offered: boolean }
  status: 'pricing' | 'priced' | 'failed'
  suggested_price: string | null
  price_override: string | null
  /** what it sells at (own price, else the sliced one); null unless priced */
  price: string | null
  zip_url: string | null
  failure_reason: string
  /** the design printed ahead in this frame (#361), or null until made */
  stock: DesignStockRef | null
  /** the frame's desk stand for the design's orientation (all-black frames), or null */
  stand: DesignStockRef | null
}

export interface DesignStockRef {
  product: number
  sku: string
  available: number
}

/** GET /store-showcase/: a card in the store home page's "More from the workshop" row (#300). */
export interface ShowcaseItem {
  id: number
  title: string
  text: string
  /** a store path, e.g. /photo/honeycomb; empty for no link */
  link: string
  badge: 'none' | 'new' | 'coming_soon'
  /** 1, 2, ... first; 0 = no position */
  sort: number
  active: boolean
  image_url: string | null
  created_at: string
  updated_at: string
}

/** A bought component x qty on a bill of materials (GET {size}/bom/; #318). Costs only with core.view_costs. */
export interface ComponentBomLine {
  id: number
  kind: 'component'
  component: number
  component_name: string
  unit: 'pc' | 'm' | 'g'
  component_active: boolean
  qty: string
  sort_order: number
  unit_cost?: string
  line_cost?: string
}

/** A printed part on a bill of materials (#319): grams and minutes typed in, or read from its sliced .3mf. */
export interface PrintedBomLine {
  id: number
  kind: 'printed'
  name: string
  source: 'typed' | 'file'
  /** null while a file part waits for its sliced file */
  grams: string | null
  minutes: number | null
  has_file: boolean
  sort_order: number
  /** only with core.view_costs; null uses the lithophane filament cost setting */
  filament_cost_per_kg?: string | null
  /** only with core.view_costs; null while there are no numbers or it cannot be costed */
  line_cost?: string | null
}

export type BomLine = ComponentBomLine | PrintedBomLine

/** A size's or frame's bill of materials. The costs only with core.view_costs. */
export interface Bom {
  lines: BomLine[]
  components_cost?: string
  /** null when a printed part cannot be costed; `cost_problem` says why */
  printed_cost?: string | null
  total_cost?: string | null
  cost_problem?: string | null
}
