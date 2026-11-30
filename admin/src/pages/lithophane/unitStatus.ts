import type { LithophaneStatus } from '../../api/types'

export const UNIT_STATUS_LABELS: Record<LithophaneStatus, string> = {
  awaiting_photo: 'Awaiting photo',
  preview_sent: 'Preview sent',
  approved: 'Approved',
  printing: 'Printing',
  qc_done: 'QC done',
  rejected: 'Rejected',
}

/** The image types the API takes for a photo or a preview. */
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'image/heic']

const BY_EXTENSION: Record<string, string> = { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp', heic: 'image/heic' }

/** The file's image type; Windows often gives a HEIC file no type, so the extension decides then. */
export function imageType(file: File): string | null {
  if (IMAGE_TYPES.includes(file.type)) return file.type
  if (file.type) return null
  return BY_EXTENSION[file.name.split('.').pop()?.toLowerCase() ?? ''] ?? null
}
