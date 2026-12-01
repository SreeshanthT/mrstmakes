let known: boolean | null = null

/** True when this browser can draw WebGL (tests and very old browsers cannot). Checked once; the probe's
 * context is released at once, so it never counts against the browser's limit of live contexts. */
export function hasWebGL(): boolean {
  if (known !== null) return known
  try {
    const probe = document.createElement('canvas')
    const gl = (probe.getContext('webgl2') ?? probe.getContext('webgl')) as WebGLRenderingContext | null
    known = Boolean(gl)
    gl?.getExtension('WEBGL_lose_context')?.loseContext()
  } catch {
    known = false
  }
  return known
}
