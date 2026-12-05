// Sentra website: the intro, scroll reveals and small touches. Nothing here is required to read the page.
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
  const root = document.documentElement

  // ------------------------------------------------------------------ intro
  // "An eye, read" (about 5.8 s): the eye draws itself, gets scanned and blinks,
  // turns into a 1024-bit code that matches, and the wordmark opens into the site.
  // The inline script in <head> decides whether it plays.
  if (root.classList.contains('intro')) {
    try {
      playIntro()
    } catch (e) {
      root.classList.remove('intro', 'intro-hold')
    }
  }

  function playIntro() {
    const ix = document.getElementById('intro')
    const stage = document.getElementById('ix-stage')
    const SW = 1600
    const SH = 900
    const cx = SW / 2
    const cy = SH / 2
    const fit = () => {
      stage.style.transform = `scale(${Math.min(innerWidth / SW, innerHeight / SH) * (innerHeight > innerWidth ? 1.7 : 1)}) translate(-50%, -50%)`
    }
    fit()
    addEventListener('resize', fit)

    const OUT = 'cubic-bezier(.2,.8,.2,1)'
    const INOUT = 'cubic-bezier(.7,0,.3,1)'
    const BACK = 'cubic-bezier(.3,1.5,.5,1)'
    const IN = 'cubic-bezier(.6,0,.9,.4)'
    const MINT = '#2FF5B9'
    const anims = []
    const timers = []
    const a = (el, kf, o) => {
      const x = el.animate(kf, { fill: 'both', easing: OUT, ...o })
      anims.push(x)
      return x
    }
    const at = (ms, fn) => timers.push(setTimeout(fn, ms))
    const el = (cls, html = '', parent = stage) => {
      const d = document.createElement('div')
      d.className = cls
      d.innerHTML = html
      parent.appendChild(d)
      return d
    }
    const svgEl = (tag, attrs, parent) => {
      const e = document.createElementNS('http://www.w3.org/2000/svg', tag)
      for (const k in attrs) e.setAttribute(k, attrs[k])
      parent.appendChild(e)
      return e
    }

    // 1. The eye draws itself: two lids from the inner corner, then the iris pops in.
    const svg = svgEl('svg', { class: 'ix-svg', viewBox: `0 0 ${SW} ${SH}`, width: SW, height: SH }, stage)
    const eye = svgEl('g', {}, svg)
    eye.style.transformOrigin = `${cx}px ${cy}px`
    const L = cx - 300
    const R = cx + 300
    const upper = `M${L} ${cy} C ${cx - 170} ${cy - 205}, ${cx + 170} ${cy - 205}, ${R} ${cy}`
    const lower = `M${L} ${cy} C ${cx - 170} ${cy + 205}, ${cx + 170} ${cy + 205}, ${R} ${cy}`
    const lidAttrs = { fill: 'none', stroke: MINT, 'stroke-width': 7, 'stroke-linecap': 'round', pathLength: 1, 'stroke-dasharray': 1, filter: 'url(#ixglow)' }
    const defs = svgEl('defs', {}, svg)
    const glow = svgEl('filter', { id: 'ixglow', x: '-20%', y: '-20%', width: '140%', height: '140%' }, defs)
    svgEl('feGaussianBlur', { stdDeviation: 7, result: 'b' }, glow)
    const merge = svgEl('feMerge', {}, glow)
    svgEl('feMergeNode', { in: 'b' }, merge)
    svgEl('feMergeNode', { in: 'SourceGraphic' }, merge)
    const clip = svgEl('clipPath', { id: 'ixclip' }, defs)
    svgEl('path', { d: `${upper} C ${cx + 170} ${cy + 205}, ${cx - 170} ${cy + 205}, ${L} ${cy} Z` }, clip)
    const fill = svgEl('path', { d: `${upper} C ${cx + 170} ${cy + 205}, ${cx - 170} ${cy + 205}, ${L} ${cy} Z`, fill: '#0f1a17' }, eye)
    const irisG = svgEl('g', { 'clip-path': 'url(#ixclip)' }, eye)
    const iris = svgEl('g', {}, irisG)
    iris.style.transformOrigin = `${cx}px ${cy}px`
    svgEl('circle', { cx, cy, r: 112, fill: 'none', stroke: MINT, 'stroke-width': 3, 'stroke-opacity': 0.5 }, iris)
    svgEl('circle', { cx, cy, r: 96, fill: MINT }, iris)
    for (let k = 0; k < 36; k++) {
      const t = (k / 36) * Math.PI * 2
      svgEl('line', { x1: cx + Math.cos(t) * 46, y1: cy + Math.sin(t) * 46, x2: cx + Math.cos(t) * 88, y2: cy + Math.sin(t) * 88,
        stroke: '#0a7f60', 'stroke-width': 3, 'stroke-linecap': 'round', opacity: 0.55 }, iris)
    }
    svgEl('circle', { cx, cy, r: 42, fill: '#04140F' }, iris)
    svgEl('circle', { cx: cx + 26, cy: cy - 28, r: 13, fill: '#E9FFF7' }, iris)
    const up = svgEl('path', { d: upper, ...lidAttrs }, eye)
    const lo = svgEl('path', { d: lower, ...lidAttrs }, eye)
    a(up, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { delay: 150, duration: 850, easing: 'cubic-bezier(.5,0,.25,1)' })
    a(lo, [{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { delay: 250, duration: 850, easing: 'cubic-bezier(.5,0,.25,1)' })
    a(fill, [{ opacity: 0 }, { opacity: 1 }], { delay: 700, duration: 400 })
    a(iris, [{ transform: 'scale(0)' }, { transform: 'scale(1)' }], { delay: 820, duration: 600, easing: BACK })

    // 2. It gets read: corner brackets snap in, landmarks light up, a scan line sweeps across.
    const box = { x: L - 70, y: cy - 190, w: R - L + 140, h: 380 }
    const corners = [[box.x, box.y, 1, 1], [box.x + box.w, box.y, -1, 1], [box.x, box.y + box.h, 1, -1], [box.x + box.w, box.y + box.h, -1, -1]]
    const brk = svgEl('g', {}, svg)
    corners.forEach(([x, y, sx, sy], k) => {
      const c = svgEl('path', { d: `M${x} ${y + sy * 54} L${x} ${y} L${x + sx * 54} ${y}`, fill: 'none', stroke: '#F2F4F7', 'stroke-width': 5, 'stroke-linecap': 'round' }, brk)
      a(c, [{ opacity: 0, transform: `translate(${-sx * 60}px, ${-sy * 60}px)` }, { opacity: 1, transform: 'none' }],
        { delay: 1150 + k * 50, duration: 450, easing: BACK })
    })
    const pts = []
    for (let k = 1; k < 9; k++) {
      const t = k / 9
      const bez = (p0, p1, p2, p3) => (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
      const x = bez(L, cx - 170, cx + 170, R)
      pts.push([x, bez(cy, cy - 205, cy - 205, cy)], [x, bez(cy, cy + 205, cy + 205, cy)])
    }
    pts.push([L, cy], [R, cy])
    pts.sort((p, q) => p[0] - q[0])
    pts.forEach(([x, y], k) => {
      const d = svgEl('circle', { cx: x, cy: y, r: 7, fill: '#F2F4F7' }, eye)
      d.style.transformOrigin = `${x}px ${y}px`
      a(d, [{ transform: 'scale(0)', opacity: 0 }, { transform: 'scale(1.6)', opacity: 1, offset: 0.6 }, { transform: 'scale(1)', opacity: 1 }],
        { delay: 1300 + k * 35, duration: 380 })
    })
    const scan = el('ix-scan')
    scan.style.height = `${box.h}px`
    a(scan, [
      { transform: `translate(${box.x}px, ${box.y}px)`, opacity: 0 },
      { opacity: 1, offset: 0.15 },
      { opacity: 1, offset: 0.85 },
      { transform: `translate(${box.x + box.w}px, ${box.y}px)`, opacity: 0 },
    ], { delay: 1450, duration: 950, easing: INOUT })
    const tag = el('ix-tag', '<i></i><span>READING EYE REGION</span><b>0%</b>')
    tag.style.transform = `translate(${cx}px, ${box.y + box.h + 50}px)`
    a(tag, [{ opacity: 0, translate: '-50% 16px' }, { opacity: 1, translate: '-50% 0' }], { delay: 1350, duration: 450 })
    const pct = tag.querySelector('b')
    const words = tag.querySelector('span')
    const t0 = performance.now()
    const tick = () => {
      const p = Math.min(Math.max((performance.now() - t0 - 1450) / 950, 0), 1)
      pct.textContent = `${Math.round(p * 100)}%`
      if (p < 1) requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)

    // 3. A blink proves it's live.
    a(eye, [
      { transform: 'scaleY(1)' }, { transform: 'scaleY(.06)', offset: 0.45 }, { transform: 'scaleY(.06)', offset: 0.55 }, { transform: 'scaleY(1)' },
    ], { delay: 2450, duration: 300, easing: 'ease-in-out', fill: 'none' })
    at(2500, () => {
      words.textContent = 'LIVE · BLINK SEEN'
      pct.textContent = '✓'
      tag.classList.add('ok')
    })

    // 4. The eye becomes a 1024-bit code, which matches.
    const N = 32
    const CELL = 15
    const G = N * CELL
    const cv = document.createElement('canvas')
    cv.className = 'ix-bits'
    cv.width = G * 2
    cv.height = G * 2
    stage.appendChild(cv)
    cv.style.transform = `translate(${cx - G / 2}px, ${cy - G / 2}px)`
    cv.style.width = `${G}px`
    cv.style.height = `${G}px`
    const ctx = cv.getContext('2d')
    ctx.scale(2, 2)
    let s = 11
    const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647
    const cells = []
    for (let i = 0; i < N * N; i++) {
      const x = i % N
      const y = Math.floor(i / N)
      const dist = Math.hypot(x - 15.5, y - 15.5) / 22
      cells.push({ x, y, on: rnd() > 0.5, t: dist * 520 + rnd() * 160 })
    }
    let bitsStart = 0
    let matched = 0
    const draw = (now) => {
      if (!cv.isConnected) return
      if (!bitsStart) bitsStart = now
      const el2 = now - bitsStart
      ctx.clearRect(0, 0, G, G)
      const row = ((el2 / 28) % 44) - 6
      for (const c of cells) {
        const k = Math.min(Math.max((el2 - c.t) / 220, 0), 1)
        if (!k) continue
        const hot = Math.abs(c.y - row) < 2
        const m = matched ? Math.min((now - matched) / 260, 1) : 0
        let alpha = c.on ? (hot ? 1 : 0.5) : 0.14
        if (m) alpha = c.on ? 1 : 0.14 + 0.2 * (1 - m)
        ctx.globalAlpha = alpha * k
        ctx.fillStyle = c.on ? MINT : '#2b3240'
        const sz = (CELL - 4) * (0.4 + 0.6 * k)
        const o = (CELL - sz) / 2
        ctx.beginPath()
        ctx.roundRect(c.x * CELL + o, c.y * CELL + o, sz, sz, 2.5)
        ctx.fill()
      }
      requestAnimationFrame(draw)
    }
    at(2900, () => requestAnimationFrame(draw))
    a(eye, [{ transform: 'scale(1)', opacity: 1 }, { transform: 'scale(.55)', opacity: 0 }], { delay: 2850, duration: 520, easing: IN, fill: 'forwards' })
    a(brk, [{ opacity: 1 }, { opacity: 0 }], { delay: 2850, duration: 300, fill: 'forwards' })
    a(cv, [{ opacity: 0 }, { opacity: 1 }], { delay: 2900, duration: 200 })
    at(2950, () => {
      words.textContent = '1024-BIT TEMPLATE'
      pct.textContent = ''
      tag.classList.remove('ok')
    })
    a(tag, [{ transform: `translate(${cx}px, ${box.y + box.h + 50}px)` }, { transform: `translate(${cx}px, ${cy + G / 2 + 46}px)` }],
      { delay: 2850, duration: 520, easing: INOUT, fill: 'forwards' })
    at(3750, () => {
      matched = performance.now()
      words.textContent = 'MATCH · IT’S YOU'
      pct.textContent = '0.79'
      tag.classList.add('ok')
    })
    const ring = el('ix-ring')
    ring.style.width = ring.style.height = `${G + 120}px`
    ring.style.margin = `${-(G + 120) / 2}px 0 0 ${-(G + 120) / 2}px`
    a(ring, [{ transform: `translate(${cx}px, ${cy}px) scale(.85)`, opacity: 0 }, { transform: `translate(${cx}px, ${cy}px) scale(1)`, opacity: 1 }],
      { delay: 3750, duration: 420, easing: BACK })

    // 5. Everything collapses into the wordmark, which flashes open into the site.
    const shrink = { delay: 4350, duration: 380, easing: IN, fill: 'forwards' }
    a(cv, [{ transform: `translate(${cx - G / 2}px, ${cy - G / 2}px) scale(1)`, opacity: 1 }, { transform: `translate(${cx - G / 2}px, ${cy - G / 2}px) scale(.1)`, opacity: 0 }], shrink)
    a(ring, [{ transform: `translate(${cx}px, ${cy}px) scale(1)`, opacity: 1 }, { transform: `translate(${cx}px, ${cy}px) scale(.1)`, opacity: 0 }], shrink)
    a(tag, [{ opacity: 1 }, { opacity: 0 }], { delay: 4300, duration: 250, fill: 'forwards' })
    const word = el('ix-word', [...'SENTRA'].map((c) => `<i>${c}</i>`).join(''))
    word.style.transform = `translate(${cx}px, ${cy}px)`
    word.querySelectorAll('i').forEach((c, k) =>
      a(c, [{ opacity: 0, transform: 'translateY(60px) scale(.7)', filter: 'blur(10px)' }, { opacity: 1, transform: 'none', filter: 'blur(0)' }],
        { delay: 4550 + k * 55, duration: 500, easing: BACK }))
    const sub = el('ix-sub', 'Your screen. Guarded by your eyes.')
    sub.style.transform = `translate(${cx}px, ${cy + 92}px)`
    a(sub, [{ opacity: 0, translate: '-50% 14px' }, { opacity: 1, translate: '-50% 0' }], { delay: 4950, duration: 450 })
    a(word, [{ opacity: 1, scale: 1 }, { opacity: 0, scale: 1.12 }], { delay: 5650, duration: 400, easing: IN, fill: 'forwards' })
    a(sub, [{ opacity: 1 }, { opacity: 0 }], { delay: 5650, duration: 300, fill: 'forwards' })
    const core = el('ix-core')
    a(core, [
      { transform: `translate(${cx}px, ${cy}px) scale(0)`, opacity: 0 },
      { transform: `translate(${cx}px, ${cy}px) scale(2.4)`, opacity: 1, offset: 0.35 },
      { transform: `translate(${cx}px, ${cy}px) scale(7)`, opacity: 0 },
    ], { delay: 5750, duration: 550, easing: 'linear' })
    at(5850, () => root.classList.remove('intro-hold'))
    const r = Math.hypot(innerWidth, innerHeight) / 2 + 40
    if (window.CSS && CSS.registerProperty) a(ix, [{ '--ixr': '0px' }, { '--ixr': `${r}px` }], { delay: 5900, duration: 700, easing: INOUT })
    else a(ix, [{ opacity: 1 }, { opacity: 0 }], { delay: 5900, duration: 700 })

    let finished = false
    const finish = () => {
      if (finished) return
      finished = true
      timers.forEach(clearTimeout)
      anims.forEach((x) => x.cancel())
      removeEventListener('resize', fit)
      removeEventListener('keydown', skipKey)
      root.classList.remove('intro', 'intro-hold')
      ix.remove()
      try {
        sessionStorage.setItem('sentra-intro', '1')
      } catch (e) {}
    }
    const skip = () => {
      if (finished) return
      root.classList.remove('intro-hold')
      timers.forEach(clearTimeout)
      ix.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 250, fill: 'forwards' }).finished.then(finish, finish)
    }
    // Any real key skips it, but not a modifier (Ctrl+R) or a key held from before the page loaded.
    const started = performance.now()
    const skipKey = (e) => {
      if (e.repeat || performance.now() - started < 400 || ['Shift', 'Control', 'Alt', 'Meta', 'Tab', 'CapsLock'].includes(e.key)) return
      skip()
    }
    at(6650, finish)
    ix.addEventListener('click', skip)
    addEventListener('keydown', skipKey)
  }

  // ------------------------------------------------------------- page bits
  // Nav: firmer background once the page scrolls.
  const nav = document.querySelector('nav')
  const onScroll = () => nav.classList.toggle('scrolled', scrollY > 12)
  onScroll()
  addEventListener('scroll', onScroll, { passive: true })

  // Hero headline: split into words that rise one after another.
  const h1 = document.querySelector('.hero h1')
  let wi = 0
  const split = (node) => {
    ;[...node.childNodes].forEach((n) => {
      if (n.nodeType === 3) {
        const frag = document.createDocumentFragment()
        n.textContent.split(/(\s+)/).forEach((w) => {
          if (!w) return
          if (/^\s+$/.test(w)) return frag.append(w)
          const s = document.createElement('span')
          s.className = 'w'
          s.style.setProperty('--wi', wi++)
          s.textContent = w
          frag.append(s)
        })
        n.replaceWith(frag)
      } else if (n.classList && n.classList.contains('w')) {
        n.style.setProperty('--wi', wi++)              // already one word, e.g. the Windows+L key combo
      } else split(n)
    })
  }
  split(h1)

  // Reveal on scroll, staggered within each group of siblings.
  document.querySelectorAll('.head, .compare, .step, .feat, .privacy > div, .download, details, .stat')
    .forEach((e) => e.classList.add('reveal'))
  const items = document.querySelectorAll('.reveal')
  if (reduce || !('IntersectionObserver' in window)) {
    items.forEach((e) => e.classList.add('in'))
  } else {
    items.forEach((e) => {
      const group = [...e.parentElement.children].filter((c) => c.classList.contains('reveal'))
      if (!e.style.getPropertyValue('--d')) e.style.setProperty('--d', `${Math.min(group.indexOf(e), 5) * 0.06}s`)
    })
    // The hero is the first thing you see: release it at once instead of waiting to be scrolled into view.
    const hero = [...document.querySelectorAll('.hero .reveal')]
    hero.forEach((e) => e.classList.add('in'))
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => {
        if (e.isIntersecting) {
          e.target.classList.add('in')
          io.unobserve(e.target)
          // Once it has arrived, hover effects should respond without the stagger delay.
          setTimeout(() => e.target.style.setProperty('--d', '0s'), 1200)
        }
      }),
      // Start a little before the element reaches the screen, so it has arrived by the time you see it.
      { rootMargin: '0px 0px 12% 0px', threshold: 0 },
    )
    items.forEach((e) => !e.classList.contains('in') && io.observe(e))
  }

  // Stats count up when they come into view.
  const stats = document.querySelectorAll('.stat b[data-to]')
  const countUp = (b) => {
    const to = parseFloat(b.dataset.to)
    const dp = (b.dataset.to.split('.')[1] || '').length
    const num = b.querySelector('.num')
    if (reduce) return (num.textContent = to.toFixed(dp))
    const t0 = performance.now()
    const step = (now) => {
      const p = Math.min((now - t0) / 1400, 1)
      num.textContent = (to * (1 - (1 - p) ** 4)).toFixed(dp)
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }
  const counted = new Set()
  const tryCount = (b) => {
    if (counted.has(b)) return
    counted.add(b)
    setTimeout(() => countUp(b), 200)
  }
  if ('IntersectionObserver' in window) {
    const seen = new Set()
    const sio = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (!e.isIntersecting) return
      seen.add(e.target)
      if (!root.classList.contains('intro-hold')) {
        sio.unobserve(e.target)
        tryCount(e.target)
      }
    }), { threshold: 0.25 })
    stats.forEach((b) => sio.observe(b))
    // Numbers that were on screen behind the intro start once it opens; each one counts only once.
    new MutationObserver(() => {
      if (!root.classList.contains('intro-hold')) seen.forEach(tryCount)
    }).observe(root, { attributes: true, attributeFilter: ['class'] })
  } else stats.forEach(countUp)

  // Hero screenshot: tilted back at first, flattens as you scroll to it.
  const tilt = document.querySelector('.shot')
  if (tilt && !reduce) {
    const update = () => {
      const r = tilt.getBoundingClientRect()
      const t = Math.min(Math.max(1 - (r.top - innerHeight * 0.2) / (innerHeight * 0.6), 0), 1)
      tilt.style.transform = `perspective(1400px) rotateX(${(16 * (1 - t)).toFixed(2)}deg) scale(${(0.94 + 0.06 * t).toFixed(3)})`
    }
    update()
    addEventListener('scroll', () => requestAnimationFrame(update), { passive: true })
    addEventListener('resize', update)
  }

  // Follow the mouse with a page-wide glow that leaves links and controls clickable.
  const spotlight = document.querySelector('.cursor-spotlight')
  const spotlightMedia = matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)')
  if (spotlight) {
    const hideSpotlight = () => spotlight.classList.remove('visible')
    addEventListener('pointermove', (event) => {
      if (!spotlightMedia.matches || event.pointerType !== 'mouse') {
        hideSpotlight()
        return
      }
      spotlight.style.transform = `translate3d(${event.clientX}px, ${event.clientY}px, 0) translate(-50%, -50%)`
      spotlight.classList.add('visible')
    }, { passive: true })
    root.addEventListener('pointerleave', hideSpotlight)
    addEventListener('blur', hideSpotlight)
    spotlightMedia.addEventListener('change', hideSpotlight)
  }

  // Cards: a soft mint spotlight follows the pointer.
  document.querySelectorAll('.feat, .step, .stat, .grid-card').forEach((card) =>
    card.addEventListener('pointermove', (e) => {
      const r = card.getBoundingClientRect()
      card.style.setProperty('--mx', `${e.clientX - r.left}px`)
      card.style.setProperty('--my', `${e.clientY - r.top}px`)
    }),
  )

  // Comparison: the Sentra column lights up row by row when the table comes into view.
  const compare = document.querySelector('.compare')
  if (compare && 'IntersectionObserver' in window && !reduce) {
    const cio = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        cio.disconnect()
        compare.querySelectorAll('tr td:last-child').forEach((td, k) => setTimeout(() => td.classList.add('lit'), 500 + k * 160))
      }
    }, { rootMargin: '0px 0px -15% 0px', threshold: 0 })   // tall on phones, so don't wait for a share of it
    cio.observe(compare)
  } else compare && compare.querySelectorAll('tr td:last-child').forEach((td) => td.classList.add('lit'))

  // Tagline focus frame: the corner brackets lock on, then a scan line reveals the words (all in CSS).
  const pill = document.getElementById('pill')
  if (pill) {
    const open = () => pill.classList.add('open')
    if (root.classList.contains('intro-hold')) {
      const mo = new MutationObserver(() => {
        if (!root.classList.contains('intro-hold')) { mo.disconnect(); open() }
      })
      mo.observe(root, { attributes: true, attributeFilter: ['class'] })
    } else requestAnimationFrame(() => requestAnimationFrame(open))   // let the closed state paint first
  }

  // Comparison table: give every cell its column name, so phones can show one card per question.
  const table = document.querySelector('.compare table')
  if (table) {
    const heads = [...table.rows[0].cells]
    ;[...table.rows].slice(1).forEach((tr) => [...tr.cells].slice(1).forEach((td, k) => {
      const l = document.createElement('span')
      l.className = 'lbl'
      l.innerHTML = heads[k + 1].innerHTML
      td.prepend(l)
    }))
  }

  // 1024-bit template illustration with a slow scan line.
  const grid = document.getElementById('bits')
  let seed = 7
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const cells = []
  for (let i = 0; i < 1024; i++) {
    const c = document.createElement('i')
    if (rnd() > 0.5) c.className = 'on'
    c.style.setProperty('--bd', `${(Math.hypot((i % 32) - 15.5, Math.floor(i / 32) - 15.5) / 22).toFixed(2)}s`)
    grid.appendChild(c)
    cells.push(c)
  }
  if (!reduce) {
    let row = 0
    setInterval(() => {
      cells.forEach((c, i) => c.classList.toggle('hot', Math.abs(Math.floor(i / 32) - row) < 2 && c.classList.contains('on')))
      row = (row + 1) % 40
    }, 90)
  }
})()
