import { Color, DoubleSide, MeshStandardMaterial, ShaderMaterial, type Material } from 'three'
import { ABSORPTION_PER_MM, WARM } from './backlit'

const VERTEX = /* glsl */ `
attribute float thickness;
varying float vThickness;
void main() {
  vThickness = thickness;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

/** Light behind the panel: what comes through is exp(-k·(t − t_min)), tinted warm (backlit.ts). */
const FRAGMENT = /* glsl */ `
uniform float absorption;
uniform float minThickness;
uniform vec3 warm;
varying float vThickness;
void main() {
  float light = exp(-absorption * max(0.0, vThickness - minThickness));
  gl_FragColor = vec4(warm * light, 1.0);
}
`

export type Mode = 'plain' | 'lit'

/** White PLA as it looks in daylight, or the panel lit from behind. */
export function materialFor(mode: Mode, minMm: number): Material {
  if (mode === 'lit') {
    return new ShaderMaterial({
      vertexShader: VERTEX,
      fragmentShader: FRAGMENT,
      uniforms: {
        absorption: { value: ABSORPTION_PER_MM },
        minThickness: { value: minMm },
        warm: { value: new Color(...WARM) },
      },
      side: DoubleSide,
    })
  }
  return new MeshStandardMaterial({ color: 0xf4f1ea, roughness: 0.7, metalness: 0, side: DoubleSide })
}
