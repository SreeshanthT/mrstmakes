import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import Cropper, { type Area } from 'react-easy-crop'
import type { SizeOption } from '../../api/types'
import { cropToAspect, gridSize } from '../../heightmap/geometry'
import { paramsFor } from '../../heightmap/params'
import type { CropBox } from '../../heightmap/protocol'
import { useHeightmap, type Model } from '../../heightmap/useHeightmap'

const ACCEPTED = ['image/jpeg', 'image/png', 'image/webp']
const MAX_PIXELS = 40_000_000 // the server refuses bigger photos (docs/05)

export interface PhotoResult {
  /** the model with the JPEG to upload, its crop, and the size and settings it was built for */
  model: Model
}

/**
 * Choose a photo, crop it to the size, set brightness and contrast. The model is built in a worker: first
 * from a centred crop as soon as the photo is chosen, then again whenever the crop settles.
 */
export default function PhotoStep({ size, onModel }: { size: SizeOption; onModel?: (r: PhotoResult) => void }) {
  const { model, busy, error: workerError, load, adjust } = useHeightmap()
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [cropPos, setCropPos] = useState({ x: 0, y: 0 })
  const [zoom, setZoom] = useState(1)
  const [brightness, setBrightness] = useState(0)
  const [contrast, setContrast] = useState(1)
  const lastCrop = useRef<CropBox | null>(null)
  const settle = useRef<ReturnType<typeof setTimeout> | null>(null)
  // a load reads brightness and contrast when it is sent, not when the crop settled
  const tone = useRef({ brightness: 0, contrast: 1 })
  // the photo's own size, to re-crop it when the customer picks another lithophane size
  const photoSize = useRef<{ width: number; height: number } | null>(null)
  const shownSize = useRef(size.id)

  const aspect = Number(size.width_mm) / Number(size.height_mm)
  const params = paramsFor(size, brightness, contrast)

  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url)
  }, [url])

  useEffect(() => {
    if (model) onModel?.({ model })
    // the model changes whenever its inputs do
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model])

  const send = useCallback(
    async (source: File | ImageBitmap, box: CropBox) => {
      lastCrop.current = box
      try {
        const bitmap =
          source instanceof File ? await createImageBitmap(source, { imageOrientation: 'from-image' }) : source
        load(bitmap, box, paramsFor(size, tone.current.brightness, tone.current.contrast), size.id)
      } catch {
        setProblem('This photo cannot be opened. Please try another one.')
      }
    },
    [load, size],
  )

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0]
    event.target.value = ''
    if (!chosen) return
    if (!ACCEPTED.includes(chosen.type)) {
      setProblem(
        /hei[cf]/i.test(chosen.type) || /\.hei[cf]$/i.test(chosen.name)
          ? 'iPhone HEIC photos cannot be used here. Please choose a JPEG or PNG (on iPhone: Settings, Camera, Formats, Most Compatible).'
          : 'Please choose a photo: JPEG, PNG or WebP.',
      )
      return
    }
    let bitmap: ImageBitmap
    try {
      bitmap = await createImageBitmap(chosen, { imageOrientation: 'from-image' })
    } catch {
      setProblem('This photo cannot be opened. Please try another one.')
      return
    }
    const { width, height } = bitmap
    if (width * height > MAX_PIXELS) {
      bitmap.close()
      setProblem('This photo is very large. Please choose one under 40 megapixels.')
      return
    }
    setProblem(null)
    setFile(chosen)
    setUrl(URL.createObjectURL(chosen))
    setZoom(1)
    setCropPos({ x: 0, y: 0 })
    photoSize.current = { width, height }
    void send(bitmap, cropToAspect(width, height, aspect)) // the decoded photo is reused, not decoded again
  }

  // another size: keep the photo, crop it from the centre to the new shape and rebuild with its thickness
  useEffect(() => {
    if (shownSize.current === size.id) return
    shownSize.current = size.id
    if (settle.current) clearTimeout(settle.current) // a crop for the old shape must not follow
    setZoom(1)
    setCropPos({ x: 0, y: 0 })
    if (file && photoSize.current) {
      void send(file, cropToAspect(photoSize.current.width, photoSize.current.height, aspect))
    }
    // only the size matters here; the rest is read as it is now
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size.id])

  function onCropComplete(_area: Area, pixels: Area) {
    if (!file) return
    if (settle.current) clearTimeout(settle.current)
    const box = { x: Math.round(pixels.x), y: Math.round(pixels.y), width: Math.round(pixels.width), height: Math.round(pixels.height) }
    if (!(box.width >= 1 && box.height >= 1 && box.x >= 0 && box.y >= 0)) return // no real crop yet
    const last = lastCrop.current
    // the cropper reports its first crop as soon as the photo shows: the centred one already sent
    if (last && (['x', 'y', 'width', 'height'] as const).every((k) => Math.abs(last[k] - box[k]) <= 1)) return
    settle.current = setTimeout(() => void send(file, box), 250)
  }

  function change(which: 'brightness' | 'contrast', value: number) {
    const next = which === 'brightness' ? { brightness: value, contrast } : { brightness, contrast: value }
    if (which === 'brightness') setBrightness(value)
    else setContrast(value)
    tone.current = next
    if (file) adjust(paramsFor(size, next.brightness, next.contrast), size.id)
  }

  const [nx, ny] = gridSize(params)
  const message = problem ?? workerError
  return (
    <section className="photo-step" aria-label="Your photo">
      <label className="file-pick">
        <span className="btn btn-primary">{file ? 'Choose another photo' : 'Choose a photo'}</span>
        <input type="file" accept={ACCEPTED.join(',')} onChange={(e) => void choose(e)} className="visually-hidden" />
      </label>
      {message && (
        <p className="problem" role="alert">
          {message}
        </p>
      )}
      {url && (
        <div className="crop-area">
          <Cropper
            image={url}
            crop={cropPos}
            zoom={zoom}
            aspect={aspect}
            onCropChange={setCropPos}
            onZoomChange={setZoom}
            onCropComplete={onCropComplete}
            objectFit="contain"
          />
        </div>
      )}
      {file && (
        <div className="sliders">
          <label>
            Brightness
            <input
              type="range" min={-0.5} max={0.5} step={0.05} value={brightness}
              onChange={(e) => change('brightness', Number(e.target.value))}
            />
          </label>
          <label>
            Contrast
            <input
              type="range" min={0.5} max={2} step={0.05} value={contrast}
              onChange={(e) => change('contrast', Number(e.target.value))}
            />
          </label>
        </div>
      )}
      <p className="muted" role="status">
        {busy
          ? 'Preparing your lithophane…'
          : model
            ? `Model ready: ${nx + 1} × ${ny + 1} points, ${params.minMm}–${model.stats.max_thickness} mm thick, ` +
              `${(model.stats.volume_mm3 / 1000).toFixed(1)} cm³ of plastic.`
            : file
              ? ''
              : 'Choose a photo to see it as a lithophane.'}
      </p>
    </section>
  )
}
