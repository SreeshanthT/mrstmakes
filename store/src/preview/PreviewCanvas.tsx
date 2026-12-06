import { useEffect, useRef, useState } from 'react'
import {
  AmbientLight, BufferGeometry, Color, DirectionalLight, Mesh, PerspectiveCamera, Scene, WebGLRenderer, type Material,
} from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { drawBacklit } from './backlit'
import { buildPanelGeometry, thin, type Grid } from './LithophaneMesh'
import { materialFor, type Mode } from './materials'
import { hasWebGL } from './webgl'

export interface PreviewProps {
  grid: Grid
  widthMm: number
  heightMm: number
  minMm: number
}

const BACKGROUND: Record<Mode, number> = { plain: 0xf4f4f4, lit: 0x111111 }

interface Stage {
  renderer: WebGLRenderer
  scene: Scene
  camera: PerspectiveCamera
  controls: OrbitControls
  mesh: Mesh<BufferGeometry, Material>
  render: () => void
  /** the size the camera was framed for: a new model of the same size keeps the customer's view */
  framedFor: string
}

/**
 * The 3D preview: the panel in white PLA, or lit from behind ("Light on"). Drag to turn it, pinch or scroll
 * to zoom. It draws only when something changes, which keeps phones cool. Without WebGL, or when the browser
 * will not open a WebGL context, it shows the backlit picture on a 2D canvas instead.
 */
export default function PreviewCanvas({ grid, widthMm, heightMm, minMm }: PreviewProps) {
  const host = useRef<HTMLDivElement>(null)
  const flat = useRef<HTMLCanvasElement>(null)
  const stage = useRef<Stage | null>(null)
  const [mode, setMode] = useState<Mode>('lit')
  const [webgl, setWebgl] = useState(hasWebGL)

  // the scene, made once
  useEffect(() => {
    if (!webgl || !host.current) return
    const el = host.current
    let renderer: WebGLRenderer
    try {
      renderer = new WebGLRenderer({ antialias: true })
    } catch {
      setWebgl(false) // GPU blocked, too many contexts...: show the flat backlit picture
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    el.appendChild(renderer.domElement)
    const scene = new Scene()
    const camera = new PerspectiveCamera(35, 1, 1, 5000)
    scene.add(new AmbientLight(0xffffff, 0.6))
    const sun = new DirectionalLight(0xffffff, 1.2)
    sun.position.set(-150, 200, 300) // raking light shows the relief
    scene.add(sun)
    const mesh = new Mesh<BufferGeometry, Material>(new BufferGeometry(), materialFor('lit', minMm))
    scene.add(mesh)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = false
    const render = () => renderer.render(scene, camera)
    controls.addEventListener('change', render)
    const resize = () => {
      const width = el.clientWidth || 600
      const height = el.clientHeight || 400
      renderer.setSize(width, height)
      camera.aspect = width / height
      camera.updateProjectionMatrix()
      render()
    }
    const observer = new ResizeObserver(resize)
    observer.observe(el)
    stage.current = { renderer, scene, camera, controls, mesh, render, framedFor: '' }
    resize()
    return () => {
      observer.disconnect()
      controls.dispose()
      mesh.geometry.dispose()
      mesh.material.dispose()
      renderer.forceContextLoss() // give the context back now, not when the browser gets round to it
      renderer.dispose()
      renderer.domElement.remove()
      stage.current = null
    }
    // the scene is built once; the model and the mode update it below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [webgl])

  // the model: swap the geometry; frame the camera only for a new size
  useEffect(() => {
    if (!webgl) {
      if (flat.current) drawBacklit(flat.current, thin(grid), minMm)
      return
    }
    const s = stage.current
    if (!s) return
    const geometry = buildPanelGeometry(thin(grid), widthMm, heightMm)
    geometry.translate(-widthMm / 2, -heightMm / 2, 0) // turn around the middle
    s.mesh.geometry.dispose()
    s.mesh.geometry = geometry
    const size = `${widthMm}x${heightMm}`
    if (s.framedFor !== size) {
      s.camera.position.set(0, 0, Math.max(widthMm, heightMm) * 1.9)
      s.controls.target.set(0, 0, 0)
      s.controls.update()
      s.framedFor = size
    }
    s.render()
  }, [grid, widthMm, heightMm, minMm, webgl])

  // light on or off
  useEffect(() => {
    const s = stage.current
    if (!s) return
    s.mesh.material.dispose()
    s.mesh.material = materialFor(mode, minMm)
    s.scene.background = new Color(BACKGROUND[mode])
    s.render()
  }, [mode, minMm, webgl])

  return (
    <section className="preview" aria-label="3D preview">
      {webgl ? (
        <>
          <div ref={host} className="preview-stage" data-mode={mode} />
          <div className="preview-tools">
            <button type="button" className="btn btn-secondary" aria-pressed={mode === 'lit'}
              onClick={() => setMode((m) => (m === 'lit' ? 'plain' : 'lit'))}>
              {mode === 'lit' ? 'Light off' : 'Light on'}
            </button>
            <span className="muted">Drag to turn it; scroll or pinch to zoom.</span>
          </div>
        </>
      ) : (
        <>
          <canvas ref={flat} className="preview-flat" aria-label="Your lithophane, lit from behind" />
          <p className="muted">How it looks with the light on. (Your browser cannot show it in 3D.)</p>
        </>
      )}
    </section>
  )
}
