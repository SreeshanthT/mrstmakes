import { lazy, Suspense, useEffect, useState } from 'react'
import type { SizeOption } from '../../api/types'
import { paramsFor } from '../../heightmap/params'
import { centreCrop } from '../../heightmap/crop'
import { useHeightmap } from '../../heightmap/useHeightmap'
import PreviewBoundary from '../../preview/PreviewBoundary'

const PreviewCanvas = lazy(() => import('../../preview/PreviewCanvas'))

/**
 * The design lit from behind at the chosen size, built in the browser from its artwork by the same worker as a
 * photo. Needs the artwork's bucket to allow GET from the store (CORS); without it, or without WebGL, the plain
 * artwork shown beside it is all there is.
 */
export default function DesignPreview({ imageUrl, size }: { imageUrl: string; size: SizeOption }) {
  const { model, busy, error, load } = useHeightmap()
  const [art, setArt] = useState<{ url: string; blob: Blob } | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  // the artwork is downloaded once (its link lasts only minutes); a size change only crops it again
  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const res = await fetch(imageUrl, { mode: 'cors', cache: 'no-store' })
        if (!res.ok) throw new Error('artwork not available')
        const blob = await res.blob()
        if (!cancelled) setArt({ url: imageUrl, blob })
      } catch {
        if (!cancelled) setFailed(imageUrl)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [imageUrl])

  useEffect(() => {
    if (!art || art.url !== imageUrl) return
    let cancelled = false
    void (async () => {
      try {
        const bitmap = await createImageBitmap(art.blob)
        if (cancelled) {
          bitmap.close()
          return
        }
        const crop = centreCrop(bitmap.width, bitmap.height, Number(size.width_mm) / Number(size.height_mm))
        load(bitmap, crop, paramsFor(size, 0, 1), size.id) // the worker owns the bitmap now
      } catch {
        if (!cancelled) setFailed(imageUrl)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [art, imageUrl, size, load])

  if (failed === imageUrl || error) {
    return <p className="muted">The 3D preview is not available here; the picture shows the design.</p>
  }
  if (!model || model.sizeId !== size.id) return <p role="status">{busy ? 'Building the 3D preview…' : 'Loading…'}</p>
  return (
    <PreviewBoundary>
      <Suspense fallback={<p role="status">Loading the 3D preview…</p>}>
        <PreviewCanvas grid={model} widthMm={model.params.widthMm} heightMm={model.params.heightMm}
          minMm={model.params.minMm} />
      </Suspense>
    </PreviewBoundary>
  )
}
