/** The colour family of a status word, so every status badge reads the same way on every page. */
export type Tone = 'ok' | 'warn' | 'bad' | 'info' | 'neutral'

const TONES: Record<Exclude<Tone, 'neutral'>, string[]> = {
  ok: ['done', 'delivered', 'paid', 'qc_done', 'approved', 'active', 'free', 'idle', 'ready', 'priced', 'built',
    'closed', 'passed', 'completed', 'in_force', 'confirmed'],
  warn: ['new', 'pending', 'waiting', 'awaiting_photo', 'awaiting_build', 'awaiting_upload', 'preview_sent', 'planned',
    'preparing', 'pricing', 'slicing', 'paused', 'maintenance', 'needs_review', 'low', 'partially_paid'],
  bad: ['failed', 'cancelled', 'rejected', 'returned', 'lost', 'rto', 'expired', 'error', 'refunded', 'offline'],
  info: ['printing', 'busy', 'in_progress', 'in_production', 'shipped', 'running', 'ordered', 'web'],
}

export function toneOf(status: string): Tone {
  const s = status.toLowerCase()
  for (const [tone, words] of Object.entries(TONES) as [Exclude<Tone, 'neutral'>, string[]][]) {
    if (words.includes(s)) return tone
  }
  return 'neutral'
}
