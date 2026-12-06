/**
 * Lithophane geometry, the browser half of docs/05 "Lithophane geometry". The server (Python,
 * backend/apps/production/lithophane_geometry.py) builds the model it slices with the same steps; the parity
 * test runs both on the shared fixtures. To match closely, the resize is a port of Pillow's own Lanczos
 * resampling (horizontal pass, then vertical, each rounded to 8 bits), and luma uses Pillow's formula.
 */

export const MM_PER_PX = 0.4 // the nozzle width; finer only slows slicing (slicer/README.md)
export const MAX_SIDE_MM = 256 // the A1's build volume

export interface LithophaneParams {
  widthMm: number
  heightMm: number
  minMm: number
  maxMm: number
  borderMm: number
  brightness: number // added to luma (0..1 scale), -1..1
  contrast: number // luma scaled around 0.5, above 0
}

export interface Stats {
  volume_mm3: number
  max_thickness: number
  footprint: [number, number]
  detail_mm: number
}

/** A grayscale picture: luma 0..255 per pixel, row by row. */
export interface Gray {
  width: number
  height: number
  data: Uint8Array
}

/** floor(x + 0.5): the spec's rounding (Python's round() would send .5 to the even number). */
export const roundHalfUp = (x: number) => Math.floor(x + 0.5)

/** Cells across and down; the vertex grid is one larger each way. */
export function gridSize(p: LithophaneParams, mmPerPx = MM_PER_PX): [number, number] {
  return [Math.max(2, roundHalfUp(p.widthMm / mmPerPx)), Math.max(2, roundHalfUp(p.heightMm / mmPerPx))]
}

/** Pillow's "L" conversion: (r*19595 + g*38470 + b*7471 + 0x8000) >> 16, transparent areas on white. */
export function grayFromRGBA(rgba: Uint8ClampedArray | Uint8Array, width: number, height: number): Gray {
  const data = new Uint8Array(width * height)
  for (let i = 0, p = 0; p < data.length; i += 4, p++) {
    const a = rgba[i + 3] / 255
    // composite onto white first (docs/05: transparent areas are white)
    const r = Math.round(rgba[i] * a + 255 * (1 - a))
    const g = Math.round(rgba[i + 1] * a + 255 * (1 - a))
    const b = Math.round(rgba[i + 2] * a + 255 * (1 - a))
    data[p] = (r * 19595 + g * 38470 + b * 7471 + 0x8000) >> 16
  }
  return { width, height, data }
}

/** The centre crop to an aspect ratio (as the server's _crop_to_aspect), in pixels. */
export function cropToAspect(width: number, height: number, aspect: number) {
  if (width / height > aspect) {
    const w = Math.max(1, roundHalfUp(height * aspect))
    return { x: Math.floor((width - w) / 2), y: 0, width: w, height }
  }
  const h = Math.max(1, roundHalfUp(width / aspect))
  return { x: 0, y: Math.floor((height - h) / 2), width, height: h }
}

export function crop(gray: Gray, box: { x: number; y: number; width: number; height: number }): Gray {
  const data = new Uint8Array(box.width * box.height)
  for (let y = 0; y < box.height; y++) {
    const from = (box.y + y) * gray.width + box.x
    data.set(gray.data.subarray(from, from + box.width), y * box.width)
  }
  return { width: box.width, height: box.height, data }
}

// ---- Pillow's Lanczos resampling (src/libImaging/Resample.c), 8 bits per channel --------------------------

const PRECISION_BITS = 32 - 8 - 2
const ONE = 2 ** PRECISION_BITS

function sinc(x: number) {
  if (x === 0) return 1
  const px = x * Math.PI
  return Math.sin(px) / px
}

function lanczos(x: number) {
  return x >= -3 && x < 3 ? sinc(x) * sinc(x / 3) : 0
}

interface Coeffs {
  bounds: Int32Array // [xmin, count] per output pixel
  weights: Float64Array[] // fixed-point weights per output pixel
}

function coefficients(inSize: number, outSize: number): Coeffs {
  const scale = inSize / outSize
  const filterscale = Math.max(scale, 1)
  const support = 3 * filterscale
  const bounds = new Int32Array(outSize * 2)
  const weights: Float64Array[] = []
  for (let xx = 0; xx < outSize; xx++) {
    const center = (xx + 0.5) * scale
    const ss = 1 / filterscale
    const xmin = Math.max(Math.trunc(center - support + 0.5), 0)
    const xmax = Math.min(Math.trunc(center + support + 0.5), inSize) - xmin
    const k = new Float64Array(Math.max(xmax, 0))
    let ww = 0
    for (let x = 0; x < xmax; x++) {
      const w = lanczos((x + xmin - center + 0.5) * ss)
      k[x] = w
      ww += w
    }
    for (let x = 0; x < xmax; x++) {
      const v = ww !== 0 ? k[x] / ww : k[x]
      // normalize_coeffs_8bpc: round half away from zero to fixed point
      k[x] = v < 0 ? Math.trunc(-0.5 + v * ONE) : Math.trunc(0.5 + v * ONE)
    }
    bounds[xx * 2] = xmin
    bounds[xx * 2 + 1] = xmax
    weights.push(k)
  }
  return { bounds, weights }
}

function clip8(sum: number) {
  if (sum >= ONE * 256) return 255
  if (sum <= 0) return 0
  return Math.floor(sum / ONE)
}

/** Resize like Pillow's Image.resize(size, LANCZOS) on an "L" image. */
export function resizeLanczos(gray: Gray, outWidth: number, outHeight: number): Gray {
  let src = gray
  if (outWidth !== src.width) {
    const c = coefficients(src.width, outWidth)
    const out = new Uint8Array(outWidth * src.height)
    for (let y = 0; y < src.height; y++) {
      const row = y * src.width
      for (let xx = 0; xx < outWidth; xx++) {
        const xmin = c.bounds[xx * 2]
        const count = c.bounds[xx * 2 + 1]
        const k = c.weights[xx]
        let ss = ONE / 2
        for (let x = 0; x < count; x++) ss += src.data[row + xmin + x] * k[x]
        out[y * outWidth + xx] = clip8(ss)
      }
    }
    src = { width: outWidth, height: src.height, data: out }
  }
  if (outHeight !== src.height) {
    const c = coefficients(src.height, outHeight)
    const out = new Uint8Array(src.width * outHeight)
    for (let yy = 0; yy < outHeight; yy++) {
      const ymin = c.bounds[yy * 2]
      const count = c.bounds[yy * 2 + 1]
      const k = c.weights[yy]
      for (let x = 0; x < src.width; x++) {
        let ss = ONE / 2
        for (let y = 0; y < count; y++) ss += src.data[(ymin + y) * src.width + x] * k[y]
        out[yy * src.width + x] = clip8(ss)
      }
    }
    src = { width: src.width, height: outHeight, data: out }
  }
  return src
}

// ---- heightmap and stats ----------------------------------------------------------------------------------

/** The photo resampled onto the vertex grid (before brightness and contrast), cropped to the size's aspect. */
export function gridLuma(gray: Gray, p: LithophaneParams, mmPerPx = MM_PER_PX): Gray {
  const [nx, ny] = gridSize(p, mmPerPx)
  const box = cropToAspect(gray.width, gray.height, p.widthMm / p.heightMm)
  return resizeLanczos(crop(gray, box), nx + 1, ny + 1)
}

/** Thickness in mm at each vertex, (ny+1) rows of (nx+1); row 0 is the top of the picture. */
export function heightmapFromGrid(grid: Gray, p: LithophaneParams): Float64Array {
  const nx = grid.width - 1
  const ny = grid.height - 1
  const t = new Float64Array(grid.data.length)
  for (let i = 0; i < t.length; i++) {
    const l = Math.min(1, Math.max(0, (grid.data[i] / 255 - 0.5) * p.contrast + 0.5 + p.brightness))
    t[i] = p.minMm + (1 - l) * (p.maxMm - p.minMm)
  }
  const bx = roundHalfUp(p.borderMm / (p.widthMm / nx))
  const by = roundHalfUp(p.borderMm / (p.heightMm / ny))
  const w = nx + 1
  for (let y = 0; y <= ny; y++) {
    for (let x = 0; x <= nx; x++) {
      const inBorder =
        (bx > 0 && (x <= bx || x >= nx - bx)) || (by > 0 && (y <= by || y >= ny - by))
      if (inBorder) t[y * w + x] = p.maxMm
    }
  }
  return t
}

/** Volume (exactly the STL's), thickest point, footprint and the image-detail term (docs/05 "Stats"). */
export function stats(t: Float64Array, nx: number, ny: number, p: LithophaneParams): Stats {
  const w = nx + 1
  const cell = (p.widthMm / nx) * (p.heightMm / ny)
  let sum = 0
  let max = -Infinity
  let detail = 0
  for (let y = 0; y <= ny; y++) {
    for (let x = 0; x <= nx; x++) {
      const v = t[y * w + x]
      if (v > max) max = v
      if (x < nx) detail += Math.abs(t[y * w + x + 1] - v)
      if (x < nx && y < ny) {
        const a = v
        const b = t[y * w + x + 1]
        const c = t[(y + 1) * w + x]
        const d = t[(y + 1) * w + x + 1]
        sum += (a + b + c) / 3 + (b + c + d) / 3
      }
    }
  }
  const round3 = (n: number) => Math.round(n * 1000) / 1000
  return {
    volume_mm3: round3((sum * cell) / 2),
    max_thickness: round3(max),
    footprint: [p.widthMm, p.heightMm],
    detail_mm: round3(detail),
  }
}

/** The whole spec from a grayscale photo: heightmap and stats. */
export function build(gray: Gray, p: LithophaneParams, mmPerPx = MM_PER_PX) {
  const grid = gridLuma(gray, p, mmPerPx)
  const t = heightmapFromGrid(grid, p)
  return { grid, heightmap: t, nx: grid.width - 1, ny: grid.height - 1, stats: stats(t, grid.width - 1, grid.height - 1, p) }
}
