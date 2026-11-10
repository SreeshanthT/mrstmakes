import * as THREE from 'three';

const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const stageEl = document.getElementById('stage');
const canvas = document.getElementById('gl');
const hudLayer = document.getElementById('hud-layer');
const hudName = document.getElementById('hud-name');
const hudBar = document.getElementById('hud-bar');
const caps = [...document.querySelectorAll('.cap')];
const intro = document.getElementById('intro');
const hint = document.getElementById('hint');

/* ---------- scene ---------- */
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
} catch (e) {
  document.body.classList.add('no-gl');
}

const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a)); return t * t * (3 - 2 * t); };

if (renderer) {
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.localClippingEnabled = true;
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);

  scene.add(new THREE.AmbientLight(0xffffff, 0.55));
  const key = new THREE.DirectionalLight(0xffffff, 2.4); key.position.set(-6, 9, 7); scene.add(key);
  const rim = new THREE.DirectionalLight(0xffffff, 1.6); rim.position.set(7, 4, -8); scene.add(rim);
  const fill = new THREE.DirectionalLight(0xffffff, 0.5); fill.position.set(5, 2, 8); scene.add(fill);

  /* build plate */
  const plate = new THREE.Mesh(new THREE.BoxGeometry(17, 0.24, 6.4), new THREE.MeshStandardMaterial({ color: 0x0d0d0d, roughness: 0.9 }));
  plate.position.y = -0.125;
  scene.add(plate);
  const gridPts = [];
  for (let x = -8.5; x <= 8.5; x += 1) gridPts.push(x, 0.002, -3.2, x, 0.002, 3.2);
  for (let z = -3; z <= 3; z += 1) gridPts.push(-8.5, 0.002, z, 8.5, 0.002, z);
  const gg = new THREE.BufferGeometry(); gg.setAttribute('position', new THREE.Float32BufferAttribute(gridPts, 3));
  scene.add(new THREE.LineSegments(gg, new THREE.LineBasicMaterial({ color: 0x2a2a2a })));
  const plateEdge = new THREE.LineSegments(new THREE.EdgesGeometry(plate.geometry), new THREE.LineBasicMaterial({ color: 0x666666 }));
  plateEdge.position.copy(plate.position); scene.add(plateEdge);

  /* printed objects (profiles are [radius, height 0..1]) */
  const DEFS = [
    { name: 'Desk organiser', H: 2.3, x: -5, segs: 6, flat: true, pts: [[1.1, 0], [1.1, 0.85], [1.28, 1]] },
    { name: 'Spinning top', H: 2.8, x: 0, segs: 72, flat: false, pts: [[0.28, 0], [0.55, 0.1], [1.15, 0.32], [1.3, 0.48], [1.05, 0.62], [0.42, 0.74], [0.24, 0.8], [0.24, 1]] },
    { name: 'Desk vase', H: 3.3, x: 5, segs: 72, flat: false, pts: [[0.7, 0], [0.95, 0.12], [1.22, 0.4], [0.9, 0.68], [0.55, 0.84], [0.72, 1]] },
  ];
  const LAYERS = 110;

  const objs = DEFS.map((d) => {
    const spline = new THREE.SplineCurve(d.pts.map(([r, t]) => new THREE.Vector2(r, t * d.H)));
    const prof = spline.getPoints(110);
    const lathePts = [new THREE.Vector2(0, 0), ...prof];
    const rAt = (y) => {
      for (let i = 1; i < prof.length; i++) {
        if (prof[i].y >= y) {
          const a = prof[i - 1], b = prof[i];
          const t = b.y === a.y ? 0 : (y - a.y) / (b.y - a.y);
          return a.x + (b.x - a.x) * t;
        }
      }
      return prof[prof.length - 1].x;
    };
    const plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
    const mat = new THREE.MeshStandardMaterial({
      color: 0xf0f0f0, roughness: 0.5, metalness: 0.05, side: THREE.DoubleSide,
      flatShading: d.flat, clippingPlanes: [plane],
    });
    const layerH = d.H / LAYERS * 2;
    mat.onBeforeCompile = (sh) => {
      sh.uniforms.uLayer = { value: layerH };
      sh.vertexShader = sh.vertexShader
        .replace('#include <common>', '#include <common>\nvarying float vY;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvY = position.y;');
      sh.fragmentShader = sh.fragmentShader
        .replace('#include <common>', '#include <common>\nvarying float vY;\nuniform float uLayer;')
        .replace('#include <dithering_fragment>', '#include <dithering_fragment>\nfloat f = fract(vY / uLayer); float g = smoothstep(0.0, 0.2, f) * (1.0 - smoothstep(0.8, 1.0, f)); gl_FragColor.rgb *= mix(0.5, 1.0, g);');
    };
    const group = new THREE.Group();
    group.position.x = d.x;
    const body = new THREE.Mesh(new THREE.LatheGeometry(lathePts, d.segs), mat);
    group.add(body);
    const capGeo = new THREE.CircleGeometry(1, d.segs);
    capGeo.rotateX(-Math.PI / 2); capGeo.rotateY(Math.PI / 2);
    const cap = new THREE.Mesh(capGeo, new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.6, flatShading: d.flat }));
    group.add(cap);
    scene.add(group);
    return { ...d, plane, group, cap, rAt, h: 0 };
  });

  /* gantry + toolhead (generic design) */
  const white = new THREE.LineBasicMaterial({ color: 0xffffff });
  const dark = new THREE.MeshStandardMaterial({ color: 0x151515, roughness: 0.6 });
  const head = new THREE.Group();
  const bodyBox = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.8, 0.7), dark);
  bodyBox.position.y = 0.95;
  head.add(bodyBox);
  const bodyEdges = new THREE.LineSegments(new THREE.EdgesGeometry(bodyBox.geometry), white);
  bodyEdges.position.copy(bodyBox.position); head.add(bodyEdges);
  const heater = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.3, 0.4), new THREE.MeshStandardMaterial({ color: 0xdddddd, roughness: 0.4 }));
  heater.position.y = 0.42; head.add(heater);
  const nozzle = new THREE.Mesh(new THREE.ConeGeometry(0.17, 0.34, 24), new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.3, metalness: 0.4 }));
  nozzle.rotation.x = Math.PI; nozzle.position.y = 0.17; head.add(nozzle);
  const gantry = new THREE.Mesh(new THREE.BoxGeometry(20, 0.05, 0.05), new THREE.MeshStandardMaterial({ color: 0xcccccc, roughness: 0.4 }));
  const posts = [-10, 10].map((x) => {
    const p = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.5, 0.5), dark); p.position.x = x; return p;
  });
  scene.add(head, gantry, ...posts);
  head.position.set(DEFS[0].x, 3, 0);

  /* ---------- state ---------- */
  let target = 0, sp = 0, mx = 0, my = 0, smx = 0, smy = 0, visible = true, camX = DEFS[0].x * 0.55;
  const stageTop = () => stageEl.getBoundingClientRect().top + scrollY;
  const readScroll = () => {
    const span = stageEl.offsetHeight - innerHeight;
    target = clamp((scrollY - stageTop()) / span);
  };
  addEventListener('scroll', readScroll, { passive: true });
  addEventListener('pointermove', (e) => { mx = e.clientX / innerWidth - 0.5; my = e.clientY / innerHeight - 0.5; });
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; }).observe(stageEl);

  const resize = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.updateProjectionMatrix();
  };
  addEventListener('resize', () => { resize(); readScroll(); });
  resize(); readScroll(); sp = target;

  let lastStage = -1, lastCap = -2;
  const t0 = performance.now();
  const tmp = new THREE.Vector3();

  function frame() {
    requestAnimationFrame(frame);
    if (!visible) return;
    const t = (performance.now() - t0) / 1000;
    sp = reduce ? target : sp + (target - sp) * 0.08;
    smx += (mx - smx) * 0.05; smy += (my - smy) * 0.05;

    const stage = clamp(Math.floor(sp * 3 - 1e-6), 0, 2);
    let layerNow = 0, activeF = 0;
    objs.forEach((o, i) => {
      const u = clamp(sp * 3 - i);
      const f = clamp(u / 0.82);
      const eased = f;
      const layers = Math.ceil(eased * LAYERS - 1e-6);
      o.h = layers / LAYERS * o.H;
      o.plane.constant = o.h <= 0 ? -0.01 : o.h + 0.0005;
      const done = f >= 1;
      o.cap.visible = o.h > 0.002;
      const r = o.rAt(Math.min(o.h, o.H));
      o.cap.scale.set(Math.max(r, 0.001), 1, Math.max(r, 0.001));
      o.cap.position.y = o.h + 0.001;
      o.group.rotation.y = reduce ? 0 : t * 0.25 + i;
      if (i === stage) { layerNow = layers; activeF = f; }
      o.done = done;
    });

    /* head follows the active object */
    const o = objs[stage];
    const done = activeF >= 1;
    const printing = activeF > 0 && !done;
    const a = t * 3.2;
    const rad = printing ? o.rAt(o.h) * 0.8 : 0;
    const hx = o.x + Math.cos(a) * rad;
    const hz = Math.sin(a) * rad;
    const hy = o.h + (done ? 0.9 : 0.02);
    tmp.set(hx, hy, hz);
    head.position.lerp(tmp, 0.14);
    gantry.position.set(0, head.position.y + 1.45, head.position.z);
    posts.forEach((p) => p.position.set(p.position.x, head.position.y + 1.45, head.position.z));

    /* camera */
    const aspect = camera.aspect;
    const dist = Math.max(13.5, 10 / aspect);
    camX += (o.x * (aspect > 1.15 ? 0.55 : 1) - camX) * 0.05;
    const visH = 2 * dist * Math.tan(THREE.MathUtils.degToRad(17.5));
    const visW = visH * aspect;
    const wide = aspect > 1.15;
    const shiftX = wide ? visW * 0.2 : 0;
    const shiftY = wide ? 0 : visH * 0.2;
    const az = -0.18 + smx * 0.5 + (sp * 3 % 1) * 0.1;
    const el = 0.2 - smy * 0.18;
    const ty = 1.7 + o.h * 0.4 - shiftY;
    const lx = camX - shiftX;
    camera.position.set(lx + Math.sin(az) * dist, ty + Math.sin(el) * dist + 0.8, Math.cos(az) * dist);
    camera.lookAt(lx, ty, 0);

    renderer.render(scene, camera);

    /* HUD + captions */
    const capIdx = sp < 0.025 ? -1 : stage;
    if (capIdx !== lastCap) {
      lastCap = capIdx;
      caps.forEach((c, i) => c.classList.toggle('on', i === capIdx));
      intro.classList.toggle('on', capIdx === -1);
      hint.classList.toggle('on', capIdx === -1);
      document.body.classList.toggle('printing', capIdx !== -1);
    }
    if (stage !== lastStage) { lastStage = stage; hudName.textContent = objs[stage].name; }
    hudLayer.textContent = `${String(layerNow).padStart(3, '0')} / ${LAYERS}`;
    hudBar.style.transform = `scaleX(${clamp(sp)})`;
  }
  frame();
}

/* reveal on scroll */
const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { threshold: 0.15 });
document.querySelectorAll('.reveal').forEach((el) => io.observe(el));

/* nav turns into a glass bar only after scrolling */
const navEl = document.querySelector('.nav');
const navState = () => navEl.classList.toggle('scrolled', scrollY > 120);
addEventListener('scroll', navState, { passive: true });
navState();

/* always start at the hero, so the nav starts clean after a reload */
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
if (scrollY < 200) scrollTo(0, 0);

/* tell the nav whether it sits over a light or a dark section */
const navProbe = () => {
  const els = document.elementsFromPoint(innerWidth / 2, 70);
  const host = els.find((e) => !navEl.contains(e) && e.closest('section, footer'));
  const sec = host && host.closest('section, footer');
  navEl.classList.toggle('on-light', !!sec && sec.classList.contains('light'));
};
addEventListener('scroll', navProbe, { passive: true });
addEventListener('resize', navProbe);
navProbe();
