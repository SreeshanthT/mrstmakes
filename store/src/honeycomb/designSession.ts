/** The ready-made honeycomb design being ordered in this tab, so a reload (or the home page) goes back to its
 * checkout instead of making a second quote. */
const KEY = 'msm.store.honeycombDesign'

export interface SavedDesignQuote {
  token: string
  design: number
  /** the design and frame as the customer chose them, for the checkout to show even once off sale */
  name: string
  frame: string
  /** line art (#311): the label the checkout shows */
  style?: 'honeycomb' | 'duo' | 'line'
  /** the desk stand chosen with it (#340): ordered together through the cart */
  stand?: string | null
}

export function savedDesignQuote(design?: number): SavedDesignQuote | null {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(KEY) ?? 'null') as Partial<SavedDesignQuote> | null
    if (!saved || typeof saved.token !== 'string' || typeof saved.design !== 'number') return null
    if (design !== undefined && saved.design !== design) return null
    return { token: saved.token, design: saved.design, name: saved.name ?? '', frame: saved.frame ?? '',
      style: saved.style === 'line' || saved.style === 'duo' ? saved.style : 'honeycomb',
      stand: typeof saved.stand === 'string' ? saved.stand : null }
  } catch {
    return null
  }
}

export function saveDesignQuote(saved: SavedDesignQuote | null): void {
  try {
    if (saved) window.sessionStorage.setItem(KEY, JSON.stringify(saved))
    else window.sessionStorage.removeItem(KEY)
  } catch {
    // blocked storage: a reload just starts over
  }
}
