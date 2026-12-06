/** The 3D path with a stand-in renderer (jsdom has no WebGL): the light toggle and the framing. */
import { fireEvent, render, screen } from '@testing-library/react'
import { MeshStandardMaterial, ShaderMaterial, type Mesh, type PerspectiveCamera, type Scene } from 'three'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Grid } from './LithophaneMesh'

const state = vi.hoisted(() => ({ renders: [] as [unknown, unknown][], failRenderer: false, lost: 0 }))

vi.mock('./webgl', () => ({ hasWebGL: () => true }))
vi.mock('three', async (importOriginal) => {
  const three = await importOriginal<typeof import('three')>()
  class FakeRenderer {
    domElement = document.createElement('canvas')
    constructor() {
      if (state.failRenderer) throw new Error('Error creating WebGL context.')
    }
    setPixelRatio() {}
    setSize() {}
    render(scene: unknown, camera: unknown) {
      state.renders.push([scene, camera])
    }
    forceContextLoss() {
      state.lost += 1
    }
    dispose() {}
  }
  return { ...three, WebGLRenderer: FakeRenderer }
})

const { default: PreviewCanvas } = await import('./PreviewCanvas')

function grid(thick = 0.8): Grid {
  return { heightmap: new Float64Array(11 * 11).fill(thick), nx: 10, ny: 10 }
}

function lastMesh() {
  const [scene] = state.renders[state.renders.length - 1] as [Scene, PerspectiveCamera]
  return scene.children.find((c) => (c as Mesh).isMesh) as Mesh
}

beforeEach(() => {
  state.renders = []
  state.failRenderer = false
  state.lost = 0
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    disconnect() {}
  })
})

afterEach(() => vi.unstubAllGlobals())

describe('3D preview', () => {
  it('starts lit and the toggle switches between the backlit shader and white PLA', () => {
    render(<PreviewCanvas grid={grid()} widthMm={100} heightMm={150} minMm={0.8} />)
    expect(lastMesh().material).toBeInstanceOf(ShaderMaterial)
    fireEvent.click(screen.getByRole('button', { name: 'Light off' }))
    expect(lastMesh().material).toBeInstanceOf(MeshStandardMaterial)
    expect(screen.getByRole('button', { name: 'Light on' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('a new model of the same size keeps the customer\'s view; a new size frames again', () => {
    const { rerender } = render(<PreviewCanvas grid={grid()} widthMm={100} heightMm={150} minMm={0.8} />)
    const camera = state.renders[state.renders.length - 1][1] as PerspectiveCamera
    expect(camera.position.z).toBeCloseTo(150 * 1.9)
    camera.position.set(80, 20, 200) // the customer turned it
    rerender(<PreviewCanvas grid={grid(1.5)} widthMm={100} heightMm={150} minMm={0.8} />)
    expect(camera.position.x).toBe(80)
    rerender(<PreviewCanvas grid={grid(1.5)} widthMm={200} heightMm={250} minMm={0.8} />)
    expect([camera.position.x, camera.position.z]).toEqual([0, 250 * 1.9])
  })

  it('gives the WebGL context back when it goes away', () => {
    const { unmount } = render(<PreviewCanvas grid={grid()} widthMm={100} heightMm={150} minMm={0.8} />)
    unmount()
    expect(state.lost).toBe(1)
  })

  it('falls back to the flat picture when the browser will not open a WebGL context', () => {
    state.failRenderer = true
    render(<PreviewCanvas grid={grid()} widthMm={100} heightMm={150} minMm={0.8} />)
    expect(screen.getByLabelText('Your lithophane, lit from behind')).toBeInTheDocument()
  })
})
