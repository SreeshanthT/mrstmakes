import { fireEvent, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { LithophaneUnit, LithophaneUnitDetail } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const ROW: LithophaneUnit = {
  id: 21, unit_code: 'LP-0001', order: 7, order_no: 'MST-10003', order_item: 70, product: 11, status: 'awaiting_photo',
  size: 'A5', consent_at: null, approved_at: null, batch: null, has_photo: false, has_preview: false, photo_deleted_at: null,
  created_at: '2026-11-30T05:00:00Z',
}
const UNIT: LithophaneUnitDetail = { ...ROW, photo_url: null, preview_url: null }
const WITH_PHOTO: LithophaneUnitDetail = { ...UNIT, has_photo: true, consent_at: '2026-11-30T04:00:00Z', photo_url: '/media/lithophane/LP-0001/photo.jpg?token=g' }
const SENT: LithophaneUnitDetail = { ...WITH_PHOTO, status: 'preview_sent', has_preview: true, preview_url: '/media/lithophane/LP-0001/preview.png?token=g' }
const UPLOAD = '/media/lithophane/LP-0001/photo.jpg?token=p'

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')
const jpeg = () => new File(['x'], 'anu.jpg', { type: 'image/jpeg' })

describe('lithophane', () => {
  it('lists units with the status filter and search, also for Production', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /lithophane/': { body: page([ROW]) }, 'GET /dashboard/': { body: {} } })
    const { user } = renderApp('/lithophane', { token: 't' })
    expect(await screen.findByRole('link', { name: 'LP-0001' })).toHaveAttribute('href', '/lithophane/21')
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Lithophane' })).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Approved' }))
    await user.type(screen.getByRole('searchbox', { name: 'Search units' }), 'MST-10003')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await screen.findByRole('link', { name: 'LP-0001' })
    const last = calls.filter((c) => c.path === '/lithophane/').at(-1)!
    expect([last.query.get('status'), last.query.get('search')]).toEqual(['approved', 'MST-10003'])
  })

  it('records the photo with consent, then puts the file to the upload link without the token', async () => {
    let reads = 0
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /lithophane/21/': () => ({ body: reads++ === 0 ? UNIT : WITH_PHOTO }),
      'POST /lithophane/21/photo/': { body: { ...WITH_PHOTO, upload_url: UPLOAD } },
      'PUT /media/lithophane/LP-0001/photo.jpg': { status: 200 },
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Photo' })
    expect(screen.queryByRole('region', { name: 'Preview' })).not.toBeInTheDocument() // no photo yet
    await user.upload(within(form).getByLabelText('Photo file'), jpeg())
    await user.click(within(form).getByRole('button', { name: 'Upload photo' }))
    expect(await screen.findByText('Photo uploaded.')).toBeInTheDocument()
    const post = posts(calls)[0]
    expect(post.body).toMatchObject({ content_type: 'image/jpeg', size: 'A5' })
    expect(new Date((post.body as { consent_at: string }).consent_at).getTime()).toBeLessThanOrEqual(Date.now())
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.query.get('token')).toBe('p')
    expect(put.headers).toEqual({ 'Content-Type': 'image/jpeg' })
    expect(await screen.findByRole('img', { name: 'Photo' })).toHaveAttribute('src', WITH_PHOTO.photo_url)
    expect(await screen.findByRole('region', { name: 'Preview' })).toBeInTheDocument()
  })

  it('says to upload again when the file did not reach the storage', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /lithophane/21/': { body: UNIT },
      'POST /lithophane/21/photo/': { body: { ...WITH_PHOTO, upload_url: UPLOAD } },
      'PUT /media/lithophane/LP-0001/photo.jpg': apiError(403, 'link_expired', 'This link has expired'),
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Photo' })
    await user.upload(within(form).getByLabelText('Photo file'), jpeg())
    await user.click(within(form).getByRole('button', { name: 'Upload photo' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent('This link has expired. The file did not upload: choose it and upload again.')
    expect(calls.filter((c) => c.path === '/lithophane/21/' && c.method === 'GET').length).toBeGreaterThan(1)
  })

  it('refuses a file that is not an image the API takes', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /lithophane/21/': { body: UNIT } })
    renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Photo' })
    // the picker's accept list would hide it; a file dropped or picked as "all files" still arrives
    fireEvent.change(within(form).getByLabelText('Photo file'), { target: { files: [new File(['x'], 'a.gif', { type: 'image/gif' })] } })
    expect(within(form).getByText('Choose a JPEG, PNG, WebP or HEIC image.')).toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Upload photo' })).toBeDisabled()
  })

  it('takes a HEIC file without a type by its name', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /lithophane/21/': { body: WITH_PHOTO },
      'POST /lithophane/21/preview/': { body: { ...SENT, upload_url: '/media/lithophane/LP-0001/preview.heic?token=p' } },
      'PUT /media/lithophane/LP-0001/preview.heic': { status: 200 },
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Preview' })
    fireEvent.change(within(form).getByLabelText('Preview file'), { target: { files: [new File(['x'], 'IMG_1.HEIC', { type: '' })] } })
    await user.click(within(form).getByRole('button', { name: 'Upload preview' }))
    expect(await screen.findByText('Preview uploaded.')).toBeInTheDocument()
    expect(posts(calls)[0].body).toEqual({ content_type: 'image/heic' })
    expect(calls.find((c) => c.method === 'PUT')!.headers['Content-Type']).toBe('image/heic')
  })

  it('approves after asking, and links the approved unit to Plan batch for the Owner', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /lithophane/21/': { body: SENT },
      'POST /lithophane/21/approve/': { body: { ...SENT, status: 'approved', approved_at: '2026-11-30T06:00:00Z' } },
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Customer approved' }))
    await user.click(within(screen.getByRole('group', { name: 'Confirm approval' })).getByRole('button', { name: 'Not yet' }))
    expect(posts(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Customer approved' }))
    await user.click(screen.getByRole('button', { name: 'Yes, the customer approved' }))
    expect(await screen.findByText('Approved. The unit can now be planned onto a plate.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Plan a batch' })).toHaveAttribute('href', '/batches/new?product=11')
    expect(screen.queryByRole('region', { name: 'Photo' })).not.toBeInTheDocument()
  })

  it('shows why an approval is refused', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /lithophane/21/': { body: SENT },
      'POST /lithophane/21/approve/': apiError(409, 'preview_missing', 'Upload the preview the customer approved first'),
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Customer approved' }))
    await user.click(screen.getByRole('button', { name: 'Yes, the customer approved' }))
    expect(await screen.findByText('Upload the preview the customer approved first')).toBeInTheDocument()
    // Support plans no batches
    expect(screen.queryByRole('link', { name: 'Plan a batch' })).not.toBeInTheDocument()
  })

  it('lets Production reject a QC-done unit with a reason, and nothing else', async () => {
    const qcDone: LithophaneUnitDetail = { ...SENT, status: 'qc_done', batch: 7 }
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /lithophane/21/': { body: qcDone },
      'POST /lithophane/21/reject/': { body: { ...qcDone, status: 'rejected' } },
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Reject after QC' })
    expect(screen.getByRole('link', { name: 'Open the batch' })).toHaveAttribute('href', '/batches/7')
    expect(within(form).getByRole('button', { name: 'Reject unit' })).toBeDisabled()
    await user.type(within(form).getByLabelText('What is wrong'), 'crack across the face')
    await user.click(within(form).getByRole('button', { name: 'Reject unit' }))
    expect(await screen.findByText('Rejected. The unit goes onto a new plate to be printed again.')).toBeInTheDocument()
    expect(posts(calls)[0].body).toEqual({ reason: 'crack across the face' })
    expect(screen.getByText('MST-10003')).not.toHaveAttribute('href') // Production sees no orders
  })

  it('keeps the reason on the page when the unit moved on meanwhile', async () => {
    const qcDone: LithophaneUnitDetail = { ...SENT, status: 'qc_done', batch: 7 }
    let reads = 0
    mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /lithophane/21/': () => ({ body: reads++ === 0 ? qcDone : { ...qcDone, status: 'rejected' } }),
      'POST /lithophane/21/reject/': apiError(409, 'wrong_status', 'Lithophane is rejected; this needs qc_done', { status: 'rejected' }),
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Reject after QC' })
    await user.type(within(form).getByLabelText('What is wrong'), 'crack')
    await user.click(within(form).getByRole('button', { name: 'Reject unit' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Lithophane is rejected; this needs qc_done')
    expect(await screen.findByText('Rejected: it goes onto a new plate to be printed again.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Reject after QC' })).not.toBeInTheDocument()
  })

  it('says when an image file is missing instead of showing it broken', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /lithophane/21/': { body: WITH_PHOTO } })
    renderApp('/lithophane/21', { token: 't' })
    fireEvent.error(await screen.findByRole('img', { name: 'Photo' }))
    expect(screen.getByText('The photo file is missing. Upload it again.')).toBeInTheDocument()
  })

  it('needs the consent time, and words a storage outage once', async () => {
    const { fetchMock } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /lithophane/21/': { body: UNIT },
      'POST /lithophane/21/photo/': { body: { ...WITH_PHOTO, upload_url: UPLOAD } },
    })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Photo' })
    await user.upload(within(form).getByLabelText('Photo file'), jpeg())
    fireEvent.change(within(form).getByLabelText('Consent given at'), { target: { value: '' } })
    expect(within(form).getByText('Enter when the customer agreed.')).toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Upload photo' })).toBeDisabled()
    fireEvent.change(within(form).getByLabelText('Consent given at'), { target: { value: '2026-11-30T09:00' } })
    const real = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) => {
      if ((init?.method ?? 'GET') === 'PUT') throw new TypeError('Failed to fetch')
      return real(input, init)
    })
    await user.click(within(form).getByRole('button', { name: 'Upload photo' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'Cannot reach the file storage. Check your connection and try again. The file did not upload: choose it and upload again.',
    )
  })

  it('offers Support no reject, and Production no upload or approval', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /lithophane/21/': { body: { ...SENT, status: 'qc_done' } } })
    const { unmount } = renderApp('/lithophane/21', { token: 't' })
    await screen.findByRole('heading', { name: 'LP-0001' })
    expect(screen.queryByRole('region', { name: 'Reject after QC' })).not.toBeInTheDocument()
    unmount()
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /lithophane/21/': { body: SENT } })
    renderApp('/lithophane/21', { token: 't' })
    await screen.findByRole('heading', { name: 'LP-0001' })
    expect(screen.queryByRole('region', { name: 'Photo' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Customer approved' })).not.toBeInTheDocument()
  })

  it('shows a web unit with its settings and the print file', async () => {
    const WEB: LithophaneUnitDetail = {
      ...WITH_PHOTO, status: 'approved', source: 'store', approved_at: '2026-12-02T05:00:00Z',
      params: { crop: [10, 20, 600, 900], brightness: 0.1, contrast: 1.2 },
      thickness: { min_mm: '0.80', max_mm: '3.00', border_mm: '3.0' },
      sliced_3mf_url: '/media/lithophane/LP-0001/LP-0001.gcode.3mf?token=old',
    }
    let reads = 0
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /lithophane/21/': () => ({
      body: reads++ === 0 ? WEB : { ...WEB, sliced_3mf_url: '/media/lithophane/LP-0001/LP-0001.gcode.3mf?token=fresh' },
    }) })
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    const { user } = renderApp('/lithophane/21', { token: 't' })
    expect(await screen.findByText('Web order', { selector: '.badge' })).toBeInTheDocument()
    const web = screen.getByRole('region', { name: 'Web order' })
    expect(within(web).getByText('600 × 900 px from (10, 20)')).toBeInTheDocument()
    expect(within(web).getByText('0.80 to 3.00 mm, border 3.0 mm')).toBeInTheDocument()
    expect(within(web).getByText(/LP-0001\.gcode\.3mf/)).toBeInTheDocument()
    await user.click(within(web).getByRole('button', { name: 'Download print file (.3mf)' }))
    // a fresh link, read when staff click: the one the page loaded with may have expired
    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('/media/lithophane/LP-0001/LP-0001.gcode.3mf?token=fresh'))
    vi.unstubAllGlobals()
  })

  it('says when the print file went with the photo', async () => {
    mockApi({ 'GET /me/': { body: OWNER },
      'GET /lithophane/21/': { body: { ...WITH_PHOTO, status: 'qc_done', source: 'store', params: {}, thickness: null,
        sliced_3mf_url: null, photo_deleted_at: '2026-12-20T04:00:00Z' } } })
    renderApp('/lithophane/21', { token: 't' })
    expect(await screen.findByText('The print file was deleted with the photo.')).toBeInTheDocument()
  })

  it('a WhatsApp unit has no web block', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /lithophane/21/': { body: { ...WITH_PHOTO, source: 'whatsapp' } } })
    renderApp('/lithophane/21', { token: 't' })
    await screen.findByRole('heading', { name: 'LP-0001' })
    expect(screen.queryByRole('region', { name: 'Web order' })).not.toBeInTheDocument()
    expect(screen.queryByText('Web order')).not.toBeInTheDocument()
  })
})
