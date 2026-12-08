import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { Art, EngineNumbers, Spec } from '../../../../../web-shared/honeycomb/cells'
import { buildPiece } from '../../../honeycomb/piece3d'

const WALL = '#f6f5f1'

/**
 * The piece in 3D (#368): drag to turn it, scroll or pinch to zoom. The scene is made once; the piece is rebuilt
 * when the art, frame or settings change, and its old geometry freed. Loaded lazily, so three.js costs nothing
 * until 3D is chosen.
 */
export default function Preview3D({ art, spec, engine }: { art: Art; spec: Spec; engine: EngineNumbers }) {
  const box = useRef<HTMLDivElement>(null)
  const view = useRef<{
    renderer: THREE.WebGLRenderer
    scene: THREE.Scene
    camera: THREE.PerspectiveCamera
    controls: OrbitControls
    piece: THREE.Group
  } | null>(null)
  const [failed, setFailed] = useState(false)
  const fitted = useRef<string>('')
  const [shown, setShown] = useState({ art, spec })
  useEffect(() => {
    const t = setTimeout(() => setShown({ art, spec }), 200)
    return () => clearTimeout(t)
  }, [art, spec])

  // the scene, the light and the camera: once
  useEffect(() => {
    const el = box.current
    if (!el) return
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true })
    } catch {
      setFailed(true)
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    el.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    scene.background = new THREE.Color(WALL)
    scene.add(new THREE.HemisphereLight('#ffffff', '#b8b4aa', 1.4))
    const sun = new THREE.DirectionalLight('#ffffff', 1.6)
    sun.position.set(-0.6, 0.9, 1.4) // from the upper left, so the walls throw a little shade
    scene.add(sun)
    const camera = new THREE.PerspectiveCamera(30, 1, 1, 10000)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = true
    const piece = new THREE.Group()
    scene.add(piece)
    view.current = { renderer, scene, camera, controls, piece }
    const resize = () => {
      const w = el.clientWidth || 600
      const h = Math.round(w * 0.75)
      renderer.setSize(w, h)
      camera.aspect = w / h
      camera.updateProjectionMatrix()
    }
    resize()
    const watch = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize)
    watch?.observe(el)
    let frame = 0
    const loop = () => {
      controls.update()
      renderer.render(scene, camera)
      frame = requestAnimationFrame(loop)
    }
    loop()
    return () => {
      cancelAnimationFrame(frame)
      watch?.disconnect()
      controls.dispose()
      piece.children.forEach((m) => {
        const mesh = m as THREE.Mesh
        mesh.geometry.dispose()
        ;(mesh.material as THREE.Material).dispose()
      })
      renderer.dispose()
      renderer.forceContextLoss() // free the WebGL context now: toggling 2D and 3D must not pile them up
      renderer.domElement.remove()
      view.current = null
      fitted.current = '' // a new scene (StrictMode, a remount) places its camera again
    }
  }, [])

  // the piece: again when it changes (after a short pause, so a slider drag does not rebuild it every step); the
  // camera is placed to fit only when the frame changes
  useEffect(() => {
    const v = view.current
    if (!v) return
    for (const old of [...v.piece.children]) {
      const mesh = old as THREE.Mesh
      mesh.geometry.dispose()
      ;(mesh.material as THREE.Material).dispose()
      v.piece.remove(mesh)
    }
    const { art: piece, spec: frame } = shown
    for (const part of buildPiece(piece, frame, engine)) {
      const material = new THREE.MeshStandardMaterial({
        color: part.color ?? '#ffffff', vertexColors: part.color === null, roughness: 0.8, metalness: 0,
        side: THREE.DoubleSide,
      })
      v.piece.add(new THREE.Mesh(part.geometry, material))
    }
    const key = `${frame.outer[0]}x${frame.outer[1]}`
    if (fitted.current !== key) {
      fitted.current = key
      const size = Math.max(frame.outer[0], frame.outer[1])
      // a little from below and to the side, so the relief shows at once
      v.camera.position.set(size * 0.35, -size * 0.25, size * 1.9)
      v.controls.target.set(0, 0, 0)
      v.controls.update()
    }
  }, [shown, engine])

  if (failed) return <p className="muted">This browser cannot draw 3D (WebGL). The 2D preview shows the piece.</p>
  return <div ref={box} className="tune-3d" aria-label="3D preview: drag to turn, scroll to zoom" role="img" />
}
