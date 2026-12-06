/** The shop (docs/06 "/store/shop/"; #338): our stocked products at their store price. */
import { api } from './client'

export interface ShopItem {
  sku: string
  name: string
  category: string
  price: string
  image_url: string
  image_alt: string
  in_stock: boolean
}

export interface ShopProduct {
  sku: string
  name: string
  category: string
  price: string
  description: string
  specs: { label: string; value: string }[]
  images: { url: string; alt: string }[]
  in_stock: boolean
  few_left: boolean
}

export const CATEGORY_NAMES: Record<string, string> = {
  'brain-toy': 'Brain toys', decor: 'Decor', gadget: 'Gadgets', toy: 'Toys', accessory: 'Accessories',
  lithophane: 'Lithophanes', honeycomb: 'Honeycomb',
}

export const shop = {
  list: (category: string, signal?: AbortSignal) =>
    api.get<{ categories: string[]; products: ShopItem[] }>(
      `/store/shop/${category ? `?category=${encodeURIComponent(category)}` : ''}`, { signal }),
  get: (sku: string, signal?: AbortSignal) => api.get<ShopProduct>(`/store/shop/${encodeURIComponent(sku)}/`, { signal }),
}
