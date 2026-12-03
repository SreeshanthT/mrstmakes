import type { CuratedField, SlicerValue } from '../../api/types'

/** A curated setting as the input shows it: the first value of a per-extruder list. */
export function shown(value: SlicerValue | undefined): string {
  if (value === undefined) return ''
  return Array.isArray(value) ? (value[0] ?? '') : value
}

/** One value as Advanced shows it: a list, or text that would not survive as one plain line, as JSON. */
function asLine(value: SlicerValue): string {
  if (Array.isArray(value)) return JSON.stringify(value)
  // multi-line G-code, or text that would read back as JSON or with other spaces
  const plain = !/[\n\r]/.test(value) && value === value.trim() && !value.startsWith('"') && !value.startsWith('[')
  return plain ? value : JSON.stringify(value)
}

/** Overrides that are not curated, as "key = value" lines for the Advanced box. */
export function advancedText(overrides: Record<string, SlicerValue>, curated: Record<string, CuratedField>): string {
  return Object.entries(overrides)
    .filter(([key]) => !(key in curated))
    .map(([key, value]) => `${key} = ${asLine(value)}`)
    .join('\n')
}

/**
 * The Advanced box back into overrides: one "key = value" per line, blank lines and lines starting with # are
 * skipped. A value written as a JSON list is sent as a list, one written as a JSON string (how multi-line G-code
 * is shown) as that text. Lines without "=" come back in `bad`.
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
    if (value.startsWith('[') || value.startsWith('"')) {
      try {
        const parsed: unknown = JSON.parse(value)
        if (Array.isArray(parsed)) {
          values[key] = parsed.map(String)
          continue
        }
        if (typeof parsed === 'string') {
          values[key] = parsed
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
