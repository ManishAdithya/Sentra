// Sentra website: WebGL scenes (Three.js r128, loaded from cdnjs).
//  1. The hero eye: ~17k additive particles. Iris fibres are clipped by eyelids that blink, the pupil
//     follows the pointer, HUD rings turn, and a scan line sweeps. The intro flies out of it.
//  2. The pipeline: 4096 particles morph between six formations as the steps scroll by
//     (face landmarks → blinking eyes → eye-band crop → feature bars → 1024-bit cube → bit-by-bit match).
// Exposes window.SentraGL for main.js. If WebGL or Three is missing, the page still works.
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
  const root = document.documentElement
  const api = { ready: false }
  window.SentraGL = api
  if (!window.THREE) { root.classList.add('no-gl'); return }
  const T = window.THREE
  const MINT = new T.Color('#2FF5B9')
  const CYAN = new T.Color('#19D3F0')
  const WHITE = new T.Color('#E9FFF7')
  const RED = new T.Color('#FF4D5E')
  const lerp = (a, b, t) => a + (b - a) * t
  const clamp = (v, a, b) => Math.min(Math.max(v, a), b)
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)
  let seed = 3
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const gauss = () => { let u = 0; for (let i = 0; i < 4; i++) u += rnd(); return (u - 2) / 2 }

  function makeRenderer(canvas) {
    try {
      const r = new T.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: 'high-performance' })
      r.setPixelRatio(Math.min(devicePixelRatio || 1, 2))
      r.setClearColor(0x000000, 0)
      return r
    } catch (e) { return null }
  }
  const sprite = `
    varying vec3 vColor; varying float vAlpha;
    void main() {
      vec2 c = gl_PointCoord - .5; float d = length(c);
      float a = smoothstep(.5, .0, d); a = a * a * (1.4 - d);
      if (a < .01) discard;
      gl_FragColor = vec4(vColor, a * vAlpha);
    }`

  // ================================================================== hero eye
  const irisCanvas = document.getElementById('iris')
  const eye = irisCanvas && initEye(irisCanvas)
  api.eye = eye

  function initEye(canvas) {
    const renderer = makeRenderer(canvas)
    if (!renderer) { root.classList.add('no-gl'); return null }
    const scene = new T.Scene()
    const camera = new T.PerspectiveCamera(35, 1, 0.1, 200)
    camera.position.set(0, 0, 24)
    const group = new T.Group()
    scene.add(group)

    const W = 4.6, H = 2.25           // eye half-width and lid height
    const pos = [], col = [], size = [], kind = [], spin = [], rand = []
    const push = (x, y, z, c, s, k, sp = 0, b = 1) => {
      pos.push(x, y, z); col.push(c.r * b, c.g * b, c.b * b); size.push(s); kind.push(k); spin.push(sp); rand.push(rnd())
    }
    // iris fibres
    const FIB = 760
    for (let f = 0; f < FIB; f++) {
      const a0 = (f / FIB) * Math.PI * 2
      const crypt = rnd() < 0.12 ? 0.35 : 1
      const wob = (rnd() - 0.5) * 0.18
      for (let k = 0; k < 15; k++) {
        const t = k / 14
        const r = 1.0 + t * 1.58 + gauss() * 0.02
        const a = a0 + Math.sin(t * 6 + f) * 0.012 + wob * t
        const collar = Math.exp(-Math.pow((r - 1.6) / 0.12, 2))
        const b = (0.35 + 0.5 * (1 - t) + 0.9 * collar) * crypt * (0.6 + rnd() * 0.5)
        const c = new T.Color().copy(MINT).lerp(CYAN, clamp(t * 1.1 + gauss() * 0.15, 0, 1))
        push(Math.cos(a) * r, Math.sin(a) * r, -0.18 * t, c, 1.1 + rnd() * 1.2, 0, 0, b)
      }
    }
    for (let i = 0; i < 700; i++) { const a = rnd() * 6.283; push(Math.cos(a) * 1.0, Math.sin(a) * 1.0, 0.02, WHITE, 1.6, 0, 0, 0.9) }       // pupil rim
    for (let i = 0; i < 1300; i++) { const a = rnd() * 6.283, r = 2.62 + gauss() * 0.05; push(Math.cos(a) * r, Math.sin(a) * r, -0.2, CYAN, 1.4, 0, 0, 0.7) } // limbus
    for (let i = 0; i < 80; i++) push(0.75 + gauss() * 0.14, 0.8 + gauss() * 0.12, 0.3, WHITE, 2.6, 5, 0, 1.3)                                     // glint
    // eyelids (kind 1 upper, 2 lower); every 24th point is a landmark
    for (const k of [1, 2]) {
      for (let i = 0; i <= 300; i++) {
        const x = -W + (2 * W * i) / 300
        const lm = i % 25 === 0
        push(x, 0, 0.1, lm ? WHITE : MINT, lm ? 5.5 : 1.8, k, 0, lm ? 1.6 : 0.95)
        if (!lm) push(x + gauss() * 0.04, 0, 0.1, MINT, 1.2, k, 0, 0.4)
      }
    }
    // brow: a band of short slanted strokes above the eye
    for (let i = 0; i < 900; i++) {
      const t = rnd()
      const x = -W * 0.95 + t * W * 2.05
      const y = 3.05 + Math.sin(t * Math.PI) * 0.75 - t * 0.25 + gauss() * 0.16
      push(x, y, 0.05, new T.Color().copy(MINT).lerp(CYAN, t), 1.1, 3, 0, 0.35 + rnd() * 0.25)
    }
    // HUD rings (kind 3: unclipped; spin = angular speed)
    const ring = (r, n, sp, b, s = 1.2, gaps = 0, c = MINT) => {
      for (let i = 0; i < n; i++) {
        const a = (i / n) * Math.PI * 2
        if (gaps && Math.sin(a * gaps) < -0.2) continue
        push(Math.cos(a) * r, Math.sin(a) * r, -0.6, c, s, 3, sp, b)
      }
    }
    ring(5.6, 1400, 0.05, 0.4, 1.1, 6)
    ring(6.3, 240, -0.03, 0.55, 2.2)
    for (let i = 0; i < 72; i++) {       // ticks
      const a = (i / 72) * Math.PI * 2, long = i % 6 === 0
      for (let k = 0; k < (long ? 7 : 3); k++) { const r = 6.65 + k * 0.07; push(Math.cos(a) * r, Math.sin(a) * r, -0.6, long ? WHITE : MINT, 1.3, 3, -0.03, long ? 0.7 : 0.4) }
    }
    for (let i = 0; i < 420; i++) { const a = -0.5 + (i / 420) * 1.25; push(Math.cos(a) * 5.15, Math.sin(a) * 5.15, -0.5, MINT, 1.7, 3, 0.16, 0.9) }    // fast arc
    for (let i = 0; i < 300; i++) { const a = 2.6 + (i / 300) * 0.9; push(Math.cos(a) * 5.15, Math.sin(a) * 5.15, -0.5, CYAN, 1.7, 3, 0.16, 0.8) }
    // dust
    for (let i = 0; i < 2200; i++) {
      const r = 7 + rnd() * 16, a = rnd() * 6.283, z = (rnd() - 0.5) * 18
      push(Math.cos(a) * r, Math.sin(a) * r * 0.7, z, rnd() < 0.7 ? MINT : CYAN, 0.8 + rnd() * 1.4, 4, 0, 0.15 + rnd() * 0.35)
    }

    const geo = new T.BufferGeometry()
    geo.setAttribute('position', new T.Float32BufferAttribute(pos, 3))
    geo.setAttribute('aColor', new T.Float32BufferAttribute(col, 3))
    geo.setAttribute('aSize', new T.Float32BufferAttribute(size, 1))
    geo.setAttribute('aKind', new T.Float32BufferAttribute(kind, 1))
    geo.setAttribute('aSpin', new T.Float32BufferAttribute(spin, 1))
    geo.setAttribute('aRand', new T.Float32BufferAttribute(rand, 1))
    const uniforms = {
      uTime: { value: 0 }, uOpen: { value: 1 }, uScan: { value: -10 }, uPR: { value: renderer.getPixelRatio() },
      uLook: { value: new T.Vector2() }, uPupil: { value: 1 }, uFade: { value: 1 }, uHud: { value: 1 }, uDanger: { value: 0 },
    }
    const mat = new T.ShaderMaterial({
      uniforms, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
      vertexShader: `
        attribute vec3 aColor; attribute float aSize, aKind, aSpin, aRand;
        uniform float uTime, uOpen, uScan, uPR, uPupil, uFade, uHud, uDanger; uniform vec2 uLook;
        varying vec3 vColor; varying float vAlpha;
        const float W = ${W.toFixed(2)}; const float H = ${H.toFixed(2)};
        float lid(float x) { float u = clamp(x / W, -1., 1.); return H * pow(max(0., 1. - u * u), .8); }
        void main() {
          vec3 p = position; float a = 1.;
          vec3 c = aColor;
          if (aKind < .5 || aKind > 4.5) {                       // iris + glint
            float r = length(p.xy);
            if (aKind < .5 && r > .02) {
              float t = clamp((r - 1.) / 1.58, 0., 1.);
              float nr = r < 1.05 && r > .95 ? uPupil : mix(uPupil + .05, 2.58, t);
              if (r > 2.5) nr = r;
              float ang = atan(p.y, p.x) + uTime * .03 * (1. - t);
              p.xy = vec2(cos(ang), sin(ang)) * nr;
            }
            p.xy += uLook;
            float top = lid(p.x) * uOpen, bot = -lid(p.x) * uOpen * .82;
            a *= smoothstep(bot - .02, bot + .12, p.y) * smoothstep(top + .02, top - .12, p.y);
          } else if (aKind < 2.5) {                              // eyelids
            p.y = aKind < 1.5 ? lid(p.x) * mix(.06, 1., uOpen) : -lid(p.x) * mix(.06, .82, uOpen);
            p.y += (aRand - .5) * .05;
          } else if (aKind < 3.5) {                              // HUD + brow
            float ang = atan(p.y, p.x) + uTime * aSpin; float r = length(p.xy);
            if (aSpin != 0.) p.xy = vec2(cos(ang), sin(ang)) * r;
            a *= uHud;
          } else {                                              // dust
            p.x += sin(uTime * .15 + aRand * 40.) * .6; p.y += cos(uTime * .12 + aRand * 30.) * .5;
            a *= .6 + .4 * sin(uTime * 1.5 + aRand * 60.);
          }
          float sc = exp(-pow((p.y - uScan) * 2.2, 2.));
          if (aKind < 4.) { a += sc * 1.2; }
          c = mix(c, vec3(1., .3, .37) * length(aColor) * .7, uDanger * step(aKind, 3.5));
          vec4 mv = modelViewMatrix * vec4(p, 1.);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = aSize * uPR * (1. + sc * 1.2) * (26. / -mv.z);
          vColor = c + sc * vec3(.5, .6, .55); vAlpha = a * uFade;
        }`,
      fragmentShader: sprite,
    })
    const points = new T.Points(geo, mat)
    group.add(points)

    // ---- state
    const st = {
      w: 1, h: 1, t: 0, last: performance.now(), visible: true,
      mx: 0, my: 0, lx: 0, ly: 0,
      camZ: 24, camZTarget: 24, x: 0, xTarget: 0, y: 0, yTarget: 0,
      intro: false, nextBlink: 2.5, blinkT: -1, scanT: -1, scroll: 0,
      onBlink: null,
    }
    const layout = () => {
      const w = canvas.clientWidth || innerWidth, h = canvas.clientHeight || innerHeight
      st.w = w; st.h = h
      renderer.setSize(w, h, false)
      camera.aspect = w / h
      camera.updateProjectionMatrix()
      const vis = 2 * Math.tan((camera.fov * Math.PI) / 360) * 24
      if (w > 760) { st.xTarget = vis * camera.aspect * 0.23; st.yTarget = 0.4 }
      else { st.xTarget = 0; st.yTarget = -vis * 0.02 }
      st.scale = w > 760 ? Math.min(1, (vis * camera.aspect * 0.5) / 15) : Math.min(1, (vis * camera.aspect) / 15.5)
    }
    layout()
    addEventListener('resize', layout)
    addEventListener('pointermove', (e) => { st.mx = (e.clientX / innerWidth) * 2 - 1; st.my = (e.clientY / innerHeight) * 2 - 1 }, { passive: true })
    const io = new IntersectionObserver(([e]) => { st.visible = e.isIntersecting }, { threshold: 0 })
    io.observe(canvas)

    // project a point in the eye's local space to screen pixels (for the DOM HUD)
    const v = new T.Vector3()
    const project = (x, y) => {
      v.set(x, y, 0).applyMatrix4(points.matrixWorld).project(camera)
      return [(v.x * 0.5 + 0.5) * st.w, (-v.y * 0.5 + 0.5) * st.h]
    }

    const blink = () => { st.blinkT = 0 }
    const scan = () => { st.scanT = 0 }

    const frame = (now) => {
      requestAnimationFrame(frame)
      const dt = Math.min((now - st.last) / 1000, 0.05)
      st.last = now
      if (!st.visible && !st.intro) return
      st.t += dt
      uniforms.uTime.value = st.t
      // blink: a quick close and slower open
      if (!reduce && !st.intro && st.t > st.nextBlink && st.blinkT < 0) { blink(); st.nextBlink = st.t + 3.5 + Math.random() * 4 }
      if (st.blinkT >= 0) {
        st.blinkT += dt
        const b = st.blinkT
        uniforms.uOpen.value = b < 0.09 ? 1 - b / 0.09 : b < 0.14 ? 0 : b < 0.34 ? (b - 0.14) / 0.2 : 1
        if (b > 0.12 && b - dt <= 0.12 && st.onBlink) st.onBlink()
        if (b > 0.34) { st.blinkT = -1; uniforms.uOpen.value = 1 }
      }
      if (st.scanT >= 0) {
        st.scanT += dt
        uniforms.uScan.value = lerp(3.2, -3.2, ease(clamp(st.scanT / 1.1, 0, 1)))
        if (st.scanT > 1.2) { st.scanT = -1; uniforms.uScan.value = -10 }
      }
      // pointer: the pupil looks, the whole eye tilts a little
      st.lx = lerp(st.lx, st.mx, 0.06); st.ly = lerp(st.ly, st.my, 0.06)
      uniforms.uLook.value.set(st.lx * 0.55, -st.ly * 0.32)
      uniforms.uPupil.value = lerp(uniforms.uPupil.value, 1 + Math.sin(st.t * 0.7) * 0.06 + (st.hover ? 0.25 : 0), 0.05)
      if (!st.intro) {
        st.x = lerp(st.x, st.xTarget, 0.05); st.y = lerp(st.y, st.yTarget, 0.05)
        st.camZ = lerp(st.camZ, 24 + st.scroll * 10, 0.08)
      }
      group.position.set(st.x, st.y + st.scroll * 3, 0)
      group.scale.setScalar(st.scale || 1)
      group.rotation.y = lerp(group.rotation.y, st.lx * 0.28 + (st.intro ? 0 : Math.sin(st.t * 0.3) * 0.05), 0.05)
      group.rotation.x = lerp(group.rotation.x, st.ly * 0.18 + st.scroll * 0.5, 0.05)
      camera.position.z = st.camZ
      renderer.render(scene, camera)
      if (api.onEyeFrame) api.onEyeFrame(project)
    }
    requestAnimationFrame(frame)

    return {
      st, uniforms, blink, scan, project, W, H,
      setScroll: (p) => { st.scroll = p },
      setHover: (h) => { st.hover = h },
      // intro: start close in with the eye shut, then pull back to the hero layout
      introStart() { st.intro = true; st.camZ = 9; st.x = 0; st.y = 0; uniforms.uOpen.value = 0; uniforms.uHud.value = 0; uniforms.uFade.value = 0 },
      introTween(ms, fn) {
        return new Promise((res) => {
          const t0 = performance.now()
          const step = (now) => {
            const p = clamp((now - t0) / ms, 0, 1)
            fn(p)
            if (p < 1) requestAnimationFrame(step); else res()
          }
          requestAnimationFrame(step)
        })
      },
      introEnd() { st.intro = false; uniforms.uOpen.value = 1; uniforms.uHud.value = 1; uniforms.uFade.value = 1; st.nextBlink = st.t + 3 },
    }
  }

  // ================================================================== pipeline morph
  const pipeCanvas = document.getElementById('pipe-gl')
  api.pipe = pipeCanvas && initPipe(pipeCanvas)

  function initPipe(canvas) {
    const renderer = makeRenderer(canvas)
    if (!renderer) return null
    const scene = new T.Scene()
    const camera = new T.PerspectiveCamera(38, 1, 0.1, 200)
    camera.position.set(0, 0, 21)
    const N = 4096
    const F = []           // formations: { p: Float32Array(N*3), c: Float32Array(N*3), s: Float32Array(N) }
    const mk = () => ({ p: new Float32Array(N * 3), c: new Float32Array(N * 3), s: new Float32Array(N) })
    const set = (f, i, x, y, z, c, b = 1, s = 1) => {
      f.p[i * 3] = x; f.p[i * 3 + 1] = y; f.p[i * 3 + 2] = z
      f.c[i * 3] = c.r * b; f.c[i * 3 + 1] = c.g * b; f.c[i * 3 + 2] = c.b * b; f.s[i] = s
    }
    const dust = (f, from) => {
      for (let i = from; i < N; i++) {
        const r = 9 + rnd() * 9, a = rnd() * 6.283, z = (rnd() - 0.5) * 16
        set(f, i, Math.cos(a) * r, Math.sin(a) * r * 0.75, z - 4, rnd() < 0.5 ? MINT : CYAN, 0.12 + rnd() * 0.18, 0.7)
      }
    }
    const almond = (t, w, h) => {       // t in 0..1 around the outline
      const a = t * Math.PI * 2
      const x = Math.cos(a) * w
      const y = Math.sin(a) * h * Math.pow(1 - Math.pow(Math.cos(a), 2), 0.15) * (Math.sin(a) > 0 ? 1 : 0.8)
      return [x, y]
    }

    // F0: face landmark mesh
    {
      const f = mk(); let i = 0
      const A = 3.3, B = 4.4, C = 2.4
      for (let la = 0; la < 34 && i < 1900; la++) {
        const v = -1 + (la / 33) * 2
        const ring = Math.max(6, Math.round(52 * Math.sqrt(1 - v * v)))
        for (let k = 0; k < ring && i < 1900; k++) {
          const u = -Math.PI / 2 + (k / (ring - 1)) * Math.PI
          const rr = Math.sqrt(1 - v * v)
          let x = Math.sin(u) * rr * A, y = v * B, z = Math.cos(u) * rr * C
          if (y < -2.2) x *= 0.75 + 0.25 * (1 + (y + 2.2) / 2.2)     // jaw taper
          const nearEye = Math.hypot(Math.abs(x) - 1.35, y - 0.6) < 1.1
          set(f, i++, x, y, z, nearEye ? MINT : CYAN, nearEye ? 1.0 : 0.5, nearEye ? 1.3 : 1.0)
        }
      }
      for (const sx of [-1, 1]) {
        for (let k = 0; k < 150; k++) { const [x, y] = almond(k / 150, 0.85, 0.42); set(f, i++, sx * 1.35 + x, 0.6 + y, 2.15, WHITE, 1.2, 1.5) }
        for (let k = 0; k < 90; k++) { const t = k / 89; set(f, i++, sx * (0.55 + t * 1.6), 1.45 + Math.sin(t * Math.PI) * 0.35, 2.05, MINT, 0.9, 1.3) }
        for (let k = 0; k < 40; k++) { const a = (k / 40) * 6.283; set(f, i++, sx * 1.35 + Math.cos(a) * 0.3, 0.6 + Math.sin(a) * 0.3, 2.2, MINT, 1.3, 1.5) }
      }
      for (let k = 0; k < 70; k++) { const t = k / 69; set(f, i++, Math.sin(t * 9) * 0.05, 0.6 - t * 2.0, 2.3 + t * 0.6, CYAN, 0.7, 1.1) }
      for (let k = 0; k < 140; k++) { const t = k / 140, a = t * 6.283; set(f, i++, Math.cos(a) * 0.95, -2.2 + Math.sin(a) * 0.32 * (Math.sin(a) > 0 ? 0.8 : 1), 2.0, CYAN, 0.7, 1.1) }
      dust(f, i); F.push(f)
    }
    // F1: two eyes, large (liveness). Eye points remember their side for the blink.
    const eyeIdx = []
    {
      const f = mk(); let i = 0
      for (const sx of [-1, 1]) {
        for (let k = 0; k < 420; k++) { const [x, y] = almond(k / 420, 3.0, 1.45); eyeIdx.push(i); set(f, i++, sx * 3.55 + x, y, 0, MINT, 1.0, 1.6) }
        for (let k = 0; k < 520; k++) {
          const a = rnd() * 6.283, r = 0.45 + Math.sqrt(rnd()) * 0.85
          eyeIdx.push(i); set(f, i++, sx * 3.55 + Math.cos(a) * r, Math.sin(a) * r, 0.1, new T.Color().copy(MINT).lerp(CYAN, r / 1.3), 0.9, 1.2)
        }
        for (let k = 0; k < 160; k++) { const t = k / 159; set(f, i++, sx * (1.0 + t * 5.2), 2.6 + Math.sin(t * Math.PI) * 0.7 - (sx < 0 ? 0 : 0), 0, CYAN, 0.55, 1.2) }
      }
      dust(f, i); F.push(f)
    }
    // F2: the 192x80 crop as a 64x24 grayscale grid
    {
      const f = mk(); let i = 0
      const GX = 64, GY = 24
      for (let gy = 0; gy < GY; gy++) for (let gx = 0; gx < GX; gx++) {
        const x = (gx / (GX - 1) - 0.5) * 11.5, y = (0.5 - gy / (GY - 1)) * 4.3
        let v = 0.55 + 0.08 * Math.sin(gx * 0.7 + gy * 0.4)
        for (const sx of [-1, 1]) {
          const ex = x - sx * 3.0, ey = y + 0.2
          const e = Math.pow(ex / 1.9, 2) + Math.pow(ey / 0.85, 2)
          if (e < 1) v = 0.85 - 0.25 * (1 - e)
          const ir = Math.hypot(ex, ey)
          if (ir < 0.65) v = 0.15 + ir * 0.4
          const brow = Math.abs(y - 1.55 + Math.pow(ex / 2.4, 2) * 0.4) < 0.28 && Math.abs(ex) < 2.4
          if (brow) v = 0.18
        }
        const c = new T.Color(v * 0.85, v, v * 0.95)
        set(f, i++, x, y, 0, c, 0.08 + Math.pow(v, 2.4) * 2.2, 2.3)
      }
      // frame corners
      for (const [cx, cy, dx, dy] of [[-6, 2.4, 1, -1], [6, 2.4, -1, -1], [-6, -2.4, 1, 1], [6, -2.4, -1, 1]]) {
        for (let k = 0; k < 30; k++) { const t = k / 29; set(f, i++, cx + dx * t * 1.2, cy, 0.1, MINT, 1.4, 1.6); set(f, i++, cx, cy + dy * t * 1.2, 0.1, MINT, 1.4, 1.6) }
      }
      dust(f, i); F.push(f)
    }
    // F3: feature bars, two rows in depth (LBP+HOG, DINOv2), fused
    {
      const f = mk(); let i = 0
      const bars = 22
      for (let row = 0; row < 2; row++) for (let b = 0; b < bars; b++) {
        const hgt = 0.6 + Math.pow(rnd(), 1.4) * 5.2
        const n = Math.round(hgt * 13)
        for (let k = 0; k < n; k++) {
          for (let w = 0; w < 3; w++) {
            const x = (b - bars / 2) * 0.5 + w * 0.11, y = -2.6 + (k / n) * hgt, z = row ? -1.8 : 0.6
            const c = row ? CYAN : MINT
            set(f, i++, x, y, z, c, 0.45 + (k / n) * 0.8, 1.2)
            if (i >= 3000) break
          }
          if (i >= 3000) break
        }
      }
      dust(f, i); F.push(f)
    }
    // F4: 1024-bit cube 16x8x8
    const bitsOn = []
    {
      const f = mk(); let i = 0
      for (let z = 0; z < 8; z++) for (let y = 0; y < 8; y++) for (let x = 0; x < 16; x++) {
        const on = rnd() > 0.5
        bitsOn.push(on)
        set(f, i++, (x - 7.5) * 0.62, (y - 3.5) * 0.62, (z - 3.5) * 0.62, on ? MINT : new T.Color('#3a4252'), on ? 1.3 : 0.5, on ? 2.4 : 1.5)
      }
      dust(f, i); F.push(f)
    }
    // F5: template vs probe, 32x32 each; differing bits in red (~21% for "you")
    {
      const f = mk(); let i = 0
      for (let plane = 0; plane < 2; plane++) for (let k = 0; k < 1024; k++) {
        const gx = k % 32, gy = Math.floor(k / 32)
        const diff = plane === 1 && rnd() < 0.21
        const on = bitsOn[k]
        const x = (gx - 15.5) * 0.24 + (plane ? 1.1 : -1.1), y = (15.5 - gy) * 0.24, z = plane ? 1.2 : -1.2
        const c = diff ? RED : on ? MINT : new T.Color('#3a4252')
        set(f, i++, x, y, z, c, diff ? 1.4 : on ? 1.1 : 0.45, diff ? 2.2 : 1.6)
      }
      dust(f, i); F.push(f)
    }

    const geo = new T.BufferGeometry()
    const P = new Float32Array(N * 3), Cc = new Float32Array(N * 3), S = new Float32Array(N), R = new Float32Array(N)
    for (let i = 0; i < N; i++) R[i] = rnd()
    P.set(F[0].p); Cc.set(F[0].c); S.set(F[0].s)
    geo.setAttribute('position', new T.BufferAttribute(P, 3))
    geo.setAttribute('aColor', new T.BufferAttribute(Cc, 3))
    geo.setAttribute('aSize', new T.BufferAttribute(S, 1))
    geo.setAttribute('aRand', new T.BufferAttribute(R, 1))
    const uniforms = { uTime: { value: 0 }, uPR: { value: renderer.getPixelRatio() } }
    const mat = new T.ShaderMaterial({
      uniforms, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
      vertexShader: `
        attribute vec3 aColor; attribute float aSize, aRand; uniform float uTime, uPR;
        varying vec3 vColor; varying float vAlpha;
        void main() {
          vec3 p = position;
          p += vec3(sin(uTime * .6 + aRand * 50.), cos(uTime * .5 + aRand * 40.), 0.) * .025;
          vec4 mv = modelViewMatrix * vec4(p, 1.);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = aSize * uPR * (62. / -mv.z);
          vColor = aColor * 1.25; vAlpha = 1.;
        }`,
      fragmentShader: sprite,
    })
    const pts = new T.Points(geo, mat)
    scene.add(pts)

    const st = { target: 0, cur: 0, visible: false, t: 0, last: performance.now(), mx: 0, my: 0 }
    const layout = () => {
      const w = canvas.clientWidth, h = canvas.clientHeight
      if (!w || !h) return
      renderer.setSize(w, h, false)
      camera.aspect = w / h
      camera.updateProjectionMatrix()
      camera.position.z = camera.aspect < 1 ? 21 / Math.max(camera.aspect, 0.55) : 21
    }
    layout()
    addEventListener('resize', layout)
    new IntersectionObserver(([e]) => { st.visible = e.isIntersecting; if (e.isIntersecting) layout() }).observe(canvas)
    canvas.parentElement.addEventListener('pointermove', (e) => {
      const r = canvas.getBoundingClientRect()
      st.mx = ((e.clientX - r.left) / r.width) * 2 - 1; st.my = ((e.clientY - r.top) / r.height) * 2 - 1
    })

    const rotAmp = [0.7, 0.18, 0.22, 0.6, 0, 0.35]
    const frame = (now) => {
      requestAnimationFrame(frame)
      const dt = Math.min((now - st.last) / 1000, 0.05)
      st.last = now
      if (!st.visible) return
      st.t += dt
      uniforms.uTime.value = st.t
      st.cur = reduce ? st.target : lerp(st.cur, st.target, 1 - Math.pow(0.002, dt))
      const k = clamp(Math.floor(st.cur), 0, F.length - 2)
      const f = clamp(st.cur - k, 0, 1)
      const A = F[k], B = F[k + 1]
      // blink the eyes in formation 1
      const bl = (st.t % 3.2) < 0.25 ? Math.abs(Math.sin(((st.t % 3.2) / 0.25) * Math.PI)) : 0
      const blinkW = (1 - Math.abs(st.cur - 1) * 1.5)
      for (let i = 0; i < N; i++) {
        const d = clamp((f * 1.5 - R[i] * 0.5), 0, 1)
        const e = ease(d)
        const i3 = i * 3
        P[i3] = lerp(A.p[i3], B.p[i3], e)
        P[i3 + 1] = lerp(A.p[i3 + 1], B.p[i3 + 1], e)
        P[i3 + 2] = lerp(A.p[i3 + 2], B.p[i3 + 2], e)
        Cc[i3] = lerp(A.c[i3], B.c[i3], e); Cc[i3 + 1] = lerp(A.c[i3 + 1], B.c[i3 + 1], e); Cc[i3 + 2] = lerp(A.c[i3 + 2], B.c[i3 + 2], e)
        S[i] = lerp(A.s[i], B.s[i], e)
      }
      if (blinkW > 0 && bl > 0) for (const i of eyeIdx) P[i * 3 + 1] *= 1 - bl * 0.92 * clamp(blinkW, 0, 1)
      geo.attributes.position.needsUpdate = true
      geo.attributes.aColor.needsUpdate = true
      geo.attributes.aSize.needsUpdate = true
      const amp = lerp(rotAmp[k], rotAmp[k + 1], ease(f))
      const cube = 1 - Math.min(Math.abs(st.cur - 4), 1)
      // the cube spins; away from it the spin settles back to the nearest whole turn
      st.spin = st.spin || 0
      if (cube > 0.3) st.spin += dt * 0.5 * cube
      else st.spin = lerp(st.spin, Math.round(st.spin / (Math.PI * 2)) * Math.PI * 2, 0.05)
      pts.rotation.y = Math.sin(st.t * 0.35) * amp + st.spin + st.mx * 0.25
      pts.rotation.x = cube * 0.45 + st.my * 0.15 + Math.sin(st.t * 0.25) * 0.05
      renderer.render(scene, camera)
    }
    requestAnimationFrame(frame)
    return { set: (p) => { st.target = clamp(p, 0, F.length - 1) }, count: F.length }
  }

  api.ready = true
})()
