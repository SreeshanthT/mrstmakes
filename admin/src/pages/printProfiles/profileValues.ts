import type { CuratedField, SlicerValue } from '../../api/types'

/** A curated setting as the input shows it: the first value of a per-extruder list. */
export function shown(value: SlicerValue | undefined): string {
  if (value === undefined) return ''
  return Array.isArray(value) ? (value[0] ?? '') : value
}

/** Overrides that are not curated, as "key = value" lines for the Advanced box (a list as JSON). */
export function advancedText(overrides: Record<string, SlicerValue>, curated: Record<string, CuratedField>): string {
  return Object.entries(overrides)
    .filter(([key]) => !(key in curated))
    .map(([key, value]) => `${key} = ${Array.isArray(value) ? JSON.stringify(value) : value}`)
    .join('\n')
}

/**
 * The Advanced box back into overrides: one "key = value" per line, blank lines and lines starting with # are
 * skipped. A value written as a JSON list is sent as a list. Lines without "=" come back in `bad`.
 */
export function parseAdvanced(text: string): { values: Record<string, SlicerValue>; bad: string[] } {
  const values: Record<string, SlicerValue> = {}
  const bad: string[] = []
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line || line.startsWith('#')) continue
    const at = line.indexOf('=')
    const key = at > 0 ? line.slice(0, at).trim() : ''
    if (!key) {
      bad.push(line)
      continue
    }
    const value = line.slice(at + 1).trim()
    if (value.startsWith('[')) {
      try {
        const list: unknown = JSON.parse(value)
        if (Array.isArray(list)) {
          values[key] = list.map(String)
          continue
        }
      } catch {
        // not JSON: send it as written and let the API say what is wrong
      }
    }
    values[key] = value
  }
  return { values, bad }
}

/** The hint under a curated input: its unit and range, or its choices. */
export function fieldHint(field: CuratedField, base?: string): string {
  const parts: string[] = []
  if (field.type === 'bool') parts.push('On or off')
  else if (field.type !== 'choice' && field.min !== undefined && field.max !== undefined) {
    parts.push(`${field.min}–${field.max}${field.unit ? ` ${field.unit}` : ''}`)
  }
  if (base) parts.push(`now ${base}`)
  return parts.join('; ')
}
