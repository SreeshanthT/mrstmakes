import type { SizeOption } from '../../api/types'
import { cm } from '../../format'

/** Switch between the sizes the shop offers (from the API, in its order) without losing the photo. */
export default function SizePicker({
  sizes,
  value,
  onChange,
}: {
  sizes: SizeOption[]
  value: SizeOption
  onChange: (size: SizeOption) => void
}) {
  return (
    <fieldset className="size-picker">
      <legend>Size</legend>
      {sizes.map((size) => (
        <label key={size.id} className={size.id === value.id ? 'size-option is-chosen' : 'size-option'}>
          <input
            type="radio"
            name="size"
            value={size.id}
            checked={size.id === value.id}
            onChange={() => onChange(size)}
          />
          <span className="size-name">{size.name}</span>
          <span className="size-dims">
            {cm(size.width_mm)} × {cm(size.height_mm)} cm
          </span>
        </label>
      ))}
    </fieldset>
  )
}
