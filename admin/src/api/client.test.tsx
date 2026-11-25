import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { writeToken } from '../auth/storage'
import { apiError, mockApi } from '../test/api'
import { Field } from '../ui/Field'
import { ApiError, api, fieldErrors, formErrorMessage, setUnauthorizedHandler } from './client'

describe('api client', () => {
  it('sends the token and query, and parses JSON', async () => {
    writeToken('abc')
    const { calls } = mockApi({ 'GET /batches/': { body: { count: 0, next: null, previous: null, results: [] } } })
    const page = await api.get<{ count: number }>('/batches/', { query: { status: 'printing', page: undefined } })
    expect(page.count).toBe(0)
    expect(calls[0].headers.Authorization).toBe('Token abc')
    expect(calls[0].query.get('status')).toBe('printing')
    expect(calls[0].query.has('page')).toBe(false)
  })

  it('turns the shared error shape into an ApiError', async () => {
    mockApi({ 'POST /batches/1/start/': apiError(409, 'printer_not_free', 'Printer A1-01 is busy') })
    const err = await api.post('/batches/1/start/').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 409, code: 'printer_not_free', message: 'Printer A1-01 is busy' })
  })

  it('calls the unauthorised handler on 401', async () => {
    writeToken('abc')
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    mockApi({ 'GET /batches/': apiError(401, 'not_authenticated', 'Invalid token.') })
    await expect(api.get('/batches/')).rejects.toBeInstanceOf(ApiError)
    expect(handler).toHaveBeenCalledOnce()
  })

  it('ignores a late 401 for a token that a new login replaced', async () => {
    writeToken('old')
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    mockApi({
      'GET /me/': () => {
        writeToken('new') // the user signed in again while this request was out
        return apiError(401, 'not_authenticated', 'Invalid token.')
      },
    })
    await expect(api.get('/me/')).rejects.toBeInstanceOf(ApiError)
    expect(handler).not.toHaveBeenCalled()
  })

  it('reports a non-JSON answer as an ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<!doctype html>', { status: 200 })))
    await expect(api.get('/me/')).rejects.toMatchObject({ code: 'bad_response' })
  })

  it('reports a network failure as an ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(api.get('/me/')).rejects.toMatchObject({ code: 'network_error' })
  })

  it('getAll follows next links across pages', async () => {
    const { calls } = mockApi({
      'GET /printers/': { body: { count: 3, next: 'http://localhost/api/v1/printers/?page=2', previous: null, results: [{ id: 1 }, { id: 2 }] } },
      'GET /printers/?page=2': { body: { count: 3, next: null, previous: 'x', results: [{ id: 3 }] } },
    })
    const rows = await api.getAll<{ id: number }>('/printers/')
    expect(rows.map((r) => r.id)).toEqual([1, 2, 3])
    expect(calls.map((c) => c.query.get('page'))).toEqual([null, '2'])
  })

  it('getAll keeps the path after /api/v1 when the link has a prefix', async () => {
    const { calls } = mockApi({
      'GET /spools/': { body: { count: 2, next: 'https://ops.example/ops/api/v1/spools/?page=2', previous: null, results: [{ id: 1 }] } },
      'GET /spools/?page=2': { body: { count: 2, next: null, previous: null, results: [{ id: 2 }] } },
    })
    expect((await api.getAll<{ id: number }>('/spools/')).map((r) => r.id)).toEqual([1, 2])
    expect(calls[1].path).toBe('/spools/')
  })

  it('returns undefined for 204', async () => {
    mockApi({ 'POST /auth/logout/': { status: 204 } })
    await expect(api.post('/auth/logout/')).resolves.toBeUndefined()
  })
})

describe('field errors', () => {
  const error = new ApiError(400, 'validation_error', 'Some inputs are not valid', {
    qty_planned: ['Ensure this value is greater than or equal to 1.'],
    spools: [{}, { grams_used: ['A valid number is required.'] }],
  })

  it('maps flat and nested fields', () => {
    expect(fieldErrors(error, 'qty_planned')).toEqual(['Ensure this value is greater than or equal to 1.'])
    expect(fieldErrors(error, 'spools')).toEqual(['A valid number is required.'])
    expect(fieldErrors(error, 'printer')).toEqual([])
    expect(fieldErrors(new Error('x'), 'printer')).toEqual([])
  })

  it('keeps the banner for messages no input shows', () => {
    expect(formErrorMessage(error, ['qty_planned', 'spools'])).toBeNull()
    expect(formErrorMessage(error, ['qty_planned'])).toBe('Some inputs are not valid')
    expect(formErrorMessage(new ApiError(409, 'wrong_status', 'Batch is printing'))).toBe('Batch is printing')
    const general = new ApiError(400, 'validation_error', 'x', { non_field_errors: ['Pick a printer.'] })
    expect(formErrorMessage(general, [])).toBe('Pick a printer.')
  })

  it('shows the message on the right input', () => {
    render(
      <>
        <Field label="Quantity" errors={fieldErrors(error, 'qty_planned')}>
          <input />
        </Field>
        <Field label="Printer" errors={fieldErrors(error, 'printer')}>
          <input />
        </Field>
      </>,
    )
    const qty = screen.getByLabelText('Quantity')
    expect(qty).toHaveAttribute('aria-invalid', 'true')
    expect(qty).toHaveAccessibleDescription('Ensure this value is greater than or equal to 1.')
    expect(screen.getByLabelText('Printer')).not.toHaveAttribute('aria-invalid')
  })
})
