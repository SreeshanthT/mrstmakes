import { useId, type ReactElement, type ReactNode } from 'react'
import { cloneElement } from 'react'

interface FieldProps {
  label: string
  /** Messages from fieldErrors(); shown under the input and linked with aria-describedby. */
  errors?: string[]
  hint?: ReactNode
  children: ReactElement<{ id?: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }>
}

export function Field({ label, errors = [], hint, children }: FieldProps) {
  const generated = useId()
  const id = children.props.id ?? generated
  const errorId = `${id}-error`
  const hintId = `${id}-hint`
  const describedBy =
    [children.props['aria-describedby'], errors.length ? errorId : null, hint ? hintId : null]
      .filter(Boolean)
      .join(' ') || undefined
  return (
    <div className={errors.length ? 'field field-invalid' : 'field'}>
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { id, 'aria-invalid': errors.length > 0 || undefined, 'aria-describedby': describedBy })}
      {hint && (
        <div className="field-hint" id={hintId}>
          {hint}
        </div>
      )}
      {errors.length > 0 && (
        <div className="field-error" id={errorId} aria-live="polite">
          {errors.join(' ')}
        </div>
      )}
    </div>
  )
}
