import type { LithophaneParams, Stats } from './geometry'

/** The crop the customer chose, in the photo's own pixels (after its EXIF orientation). */
export interface CropBox {
  x: number
  y: number
  width: number
  height: number
}

export const EXPORT_LONG_SIDE = 2400 // the uploaded photo: enough for 0.4 mm per pixel on the largest size

/** a new photo or crop: draw the crop, keep its luma, export the JPEG, then build */
export interface LoadRequest {
  type: 'load'
  bitmap: ImageBitmap
  crop: CropBox
  params: LithophaneParams
  /** the lithophane size this is for; echoed back so a model is never taken for another size's */
  sizeId: number
}

/** brightness or contrast only: reuse the photo, rebuild */
export interface AdjustRequest {
  type: 'adjust'
  params: LithophaneParams
  sizeId: number
}

export type WorkerRequest = (LoadRequest | AdjustRequest) & { id: number }

export type WorkerResponse =
  | {
      id: number
      type: 'built'
      heightmap: Float64Array
      nx: number
      ny: number
      stats: Stats
      /** the cropped photo to upload, and its crop: the ones this model was built from */
      photo: Blob
      crop: CropBox
      /** what the model was built with */
      params: LithophaneParams
      sizeId: number
    }
  | { id: number; type: 'error'; message: string }
