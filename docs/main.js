// Sentra website: intro, smooth scrolling, reveals, the guard simulator and the BioHash demo.
// Nothing here is required to read the page; gl.js draws the 3D scenes.
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches
  const root = document.documentElement
  const $ = (s, el = document) => el.querySelector(s)
  const $$ = (s, el = document) => [...el.querySelectorAll(s)]
  const clamp = (v, a, b) => Math.min(Math.max(v, a), b)
  const lerp = (a, b, t) => a + (b - a) * t
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
  const GL = window.SentraGL || {}
  const eye = GL.eye
  const GLYPHS = '01#%&*+=<>/\\[]{}ABCDEFXYZ'

  // ------------------------------------------------------------ smooth scroll
  let lenis = null
  if (!reduce && fine && window.Lenis) {
    lenis = window.sentraLenis = new Lenis({ lerp: 0.1, wheelMultiplier: 1, smoothWheel: true })
    const raf = (t) => { lenis.raf(t); requestAnimationFrame(raf) }
    requestAnimationFrame(raf)
    if (root.classList.contains('intro')) lenis.stop()
  }
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href^="#"]')
    if (!a) return
    const id = a.getAttribute('href')
    const t = id === '#top' || id === '#' ? document.body : $(id)
    if (!t) return
    e.preventDefault()
    if (lenis) lenis.scrollTo(t === document.body ? 0 : t, { offset: -10, duration: 1.4 })
    else (t === document.body ? scrollTo({ top: 0, behavior: 'smooth' }) : t.scrollIntoView({ behavior: 'smooth' }))
  })

  // ------------------------------------------------------------ text scramble
  const scramble = (el, dur = 700) => {
    const final = el.dataset.final || el.textContent
    el.dataset.final = final
    if (reduce) return (el.textContent = final)
    const t0 = performance.now()
    const step = (now) => {
      const p = clamp((now - t0) / dur, 0, 1)
      const n = Math.floor(final.length * p)
      let s = final.slice(0, n)
      for (let i = n; i < final.length; i++) s += final[i] === ' ' ? ' ' : GLYPHS[(Math.random() * GLYPHS.length) | 0]
      el.textContent = s
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }

  // ------------------------------------------------------------ intro
  const boot = $('#boot')
  let introDone = !root.classList.contains('intro')
  const afterIntro = []
  const whenIntroDone = (fn) => (introDone ? fn() : afterIntro.push(fn))
  if (!introDone) runIntro().catch(() => finishIntro())

  async function runIntro() {
    const term = $('#boot-term')
    let skipped = false
    const skip = () => { if (!skipped) { skipped = true; finishIntro(true) } }
    $('.boot-skip').addEventListener('click', skip)
    const started = performance.now()
    addEventListener('keydown', function k(e) {
      if (e.repeat || performance.now() - started < 300 || ['Shift', 'Control', 'Alt', 'Meta', 'Tab', 'CapsLock'].includes(e.key)) return
      removeEventListener('keydown', k); skip()
    })
    const lines = [
      ['t1', 'SENTRA // SECURE BOOT'],
      ['', 'camera.open(0)', 'OK'],
      ['', 'face_landmarker · 478 pts', 'OK'],
      ['', 'liveness.challenge · blink × n', 'ARMED', 'arm'],
      ['', 'biohash.key ← PBKDF2(pin, salt)', 'OK'],
      ['', 'template · 1024 bits', 'LOADED'],
    ]
    if (eye) eye.introStart()
    for (const [cls, txt, res, rc] of lines) {
      if (skipped) return
      const d = document.createElement('div')
      d.className = `bl ${cls}`
      d.innerHTML = res ? `<span>&gt; ${txt}</span><span class="dots">${'.'.repeat(80)}</span><span class="${rc || 'ok'}">${res}</span>` : `<span>${txt}</span>`
      term.appendChild(d)
      await sleep(cls ? 260 : 170)
    }
    term.insertAdjacentHTML('beforeend', '<div class="bl"><span>&gt; scanning</span><span class="cur"></span></div>')
    await sleep(380)
    if (skipped) return
    boot.classList.add('see')
    if (eye) {
      const u = eye.uniforms, st = eye.st
      await eye.introTween(1100, (p) => {
        const e = 1 - Math.pow(1 - p, 3)
        u.uFade.value = e
        u.uOpen.value = clamp((p - 0.25) / 0.6, 0, 1)
        st.camZ = lerp(8, 12.5, e)
      })
      if (skipped) return
      boot.classList.add('lock')
      eye.scan()
      await sleep(900)
      if (skipped) return
      eye.blink()
      await sleep(260)
      boot.classList.add('ok')
      scramble($('.bv-v'), 600)
      await sleep(1000)
      if (skipped) return
      boot.classList.add('out')
      releaseHero()
      const x0 = st.x, y0 = st.y
      await eye.introTween(1300, (p) => {
        const e = 1 - Math.pow(1 - p, 4)
        st.camZ = lerp(12.5, 24, e)
        st.x = lerp(x0, st.xTarget, e)
        st.y = lerp(y0, st.yTarget, e)
        u.uHud.value = e
      })
      if (skipped) return
      finishIntro()
    } else {
      boot.classList.add('ok')
      scramble($('.bv-v'), 600)
      await sleep(1100)
      boot.classList.add('out')
      releaseHero()
      await sleep(600)
      finishIntro()
    }
  }
  function releaseHero() { root.classList.remove('intro-hold') }
  function finishIntro(fast) {
    if (introDone) return
    introDone = true
    if (fast) boot.classList.add('out')
    if (eye) eye.introEnd()
    root.classList.remove('intro-hold')
    setTimeout(() => {
      root.classList.remove('intro')
      dispatchEvent(new Event('resize'))
    }, fast ? 300 : 0)
    if (lenis) lenis.start()
    try { sessionStorage.setItem('sentra-intro2', '1') } catch (e) {}
    afterIntro.splice(0).forEach((f) => f())
  }

  // ------------------------------------------------------------ reveals
  const io = 'IntersectionObserver' in window
  const revealEls = $$('.rise:not(.hero .rise), .lines:not(.hero .lines), .bars, .compare, .scramble')
  // stagger siblings that arrive together
  revealEls.forEach((e) => {
    if (!e.classList.contains('rise') || e.style.getPropertyValue('--d')) return
    const sib = [...e.parentElement.children].filter((c) => c.classList.contains('rise'))
    e.style.setProperty('--d', `${Math.min(sib.indexOf(e), 6) * 0.07}s`)
  })
  const onReveal = (el) => {
    el.classList.add('in')
    if (el.classList.contains('scramble')) scramble(el, 650)
    if (el.classList.contains('compare')) lightCompare(el)
    $$('[data-count]', el).forEach(countUp)
    if (el.classList.contains('rise')) setTimeout(() => el.style.setProperty('--d', '0s'), 1400)
  }
  if (reduce || !io) revealEls.forEach(onReveal)
  else {
    const rio = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (!e.isIntersecting) return
      rio.unobserve(e.target)
      onReveal(e.target)
    }), { rootMargin: '0px 0px -8% 0px', threshold: 0 })
    revealEls.forEach((e) => rio.observe(e))
  }
  // hero: after the intro, or at once
  const heroIn = () => {
    $$('.hero .rise, .hero .lines').forEach((e) => e.classList.add('in'))
    setTimeout(() => $('#pill').classList.add('open'), 200)
    setTimeout(() => $('#hud').classList.add('on'), 700)
  }
  if (introDone) requestAnimationFrame(() => requestAnimationFrame(heroIn))
  else new MutationObserver((m, o) => { if (!root.classList.contains('intro-hold')) { o.disconnect(); heroIn() } }).observe(root, { attributes: true, attributeFilter: ['class'] })

  function countUp(el) {
    const to = parseFloat(el.dataset.count), dp = +(el.dataset.dp || 0)
    if (reduce) return (el.textContent = to.toFixed(dp))
    const t0 = performance.now()
    const step = (now) => {
      const p = clamp((now - t0) / 1500, 0, 1)
      el.textContent = (to * (1 - Math.pow(1 - p, 4))).toFixed(dp)
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }

  // ------------------------------------------------------------ comparison
  const table = $('.compare table')
  if (table) {
    const heads = [...table.rows[0].cells]
    ;[...table.rows].slice(1).forEach((tr) => [...tr.cells].slice(1).forEach((td, k) => {
      const l = document.createElement('span')
      l.className = 'lbl2'
      l.innerHTML = heads[k + 1].innerHTML
      td.prepend(l)
    }))
  }
  function lightCompare(el) {
    $$('tr td:last-child', el).forEach((td, k) => { td.style.transitionDelay = `${0.4 + k * 0.14}s` })
    el.classList.add('lit-all')
  }

  // ------------------------------------------------------------ nav, progress, active link
  const nav = $('#nav')
  const bar = $('.progress i')
  const links = $$('nav .links a')
  const sections = links.map((a) => $(a.getAttribute('href')))
  const onScroll = () => {
    const y = scrollY
    nav.classList.toggle('scrolled', y > 20)
    const max = document.documentElement.scrollHeight - innerHeight
    bar.style.setProperty('--p', max > 0 ? (y / max).toFixed(4) : 0)
    if (eye) eye.setScroll(clamp(y / innerHeight, 0, 1.2))
    let act = -1
    sections.forEach((s, i) => { if (s && s.getBoundingClientRect().top < innerHeight * 0.4) act = i })
    links.forEach((a, i) => a.classList.toggle('act', i === act))
    pipeScroll()
  }
  addEventListener('scroll', onScroll, { passive: true })

  // ------------------------------------------------------------ pointer niceties
  if (fine && !reduce) {
    const ret = $('.reticle')
    let rx = innerWidth / 2, ry = innerHeight / 2, tx = rx, ty = ry
    addEventListener('pointermove', (e) => {
      tx = e.clientX; ty = e.clientY
      ret.classList.add('on')
      ret.classList.toggle('big', !!e.target.closest('a, button, summary, .scn'))
    }, { passive: true })
    document.addEventListener('pointerleave', () => ret.classList.remove('on'))
    const loop = () => {
      rx = lerp(rx, tx, 0.22); ry = lerp(ry, ty, 0.22)
      ret.style.transform = `translate3d(${rx}px, ${ry}px, 0)`
      requestAnimationFrame(loop)
    }
    loop()

    // magnetic buttons + glow position
    $$('.magnet, .btn').forEach((b) => {
      const inner = b.firstElementChild
      b.addEventListener('pointermove', (e) => {
        const r = b.getBoundingClientRect()
        const x = e.clientX - r.left, y = e.clientY - r.top
        b.style.setProperty('--bx', `${x}px`); b.style.setProperty('--by', `${y}px`)
        if (b.classList.contains('magnet')) {
          b.style.transform = `translate(${(x - r.width / 2) * 0.18}px, ${(y - r.height / 2) * 0.25}px)`
          if (inner) inner.style.transform = `translate(${(x - r.width / 2) * 0.08}px, ${(y - r.height / 2) * 0.1}px)`
        }
      })
      b.addEventListener('pointerleave', () => { b.style.transform = ''; if (inner) inner.style.transform = '' })
    })

    // 3D tilt cards with a following glow
    $$('.tilt').forEach((c) => {
      c.classList.add('glowable')
      c.addEventListener('pointermove', (e) => {
        const r = c.getBoundingClientRect()
        const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height
        c.style.setProperty('--mx', `${x * 100}%`); c.style.setProperty('--my', `${y * 100}%`)
        if (!c.classList.contains('in')) return
        const k = r.width > 700 ? 2.5 : 6
        c.style.transition = 'transform .15s ease-out, border-color .3s, box-shadow .4s'
        c.style.transform = `perspective(1000px) rotateX(${(0.5 - y) * k}deg) rotateY(${(x - 0.5) * k}deg) translateZ(0)`
      })
      c.addEventListener('pointerleave', () => { c.style.transition = 'transform .7s cubic-bezier(.2,.8,.2,1), border-color .3s, box-shadow .4s'; c.style.transform = '' })
    })

    // CTA hover dilates the pupil
    if (eye) $$('.hero .btn').forEach((b) => { b.addEventListener('pointerenter', () => eye.setHover(true)); b.addEventListener('pointerleave', () => eye.setHover(false)) })
  }

  // ------------------------------------------------------------ hero HUD tracks the 3D eye
  if (eye) {
    const hud = $('#hud')
    const cs = { tl: $('.hc.tl', hud), tr: $('.hc.tr', hud), bl: $('.hc.bl', hud), br: $('.hc.br', hud) }
    const tags = [$('.ht-1', hud), $('.ht-2', hud), $('.ht-3', hud), $('.ht-4', hud)]
    const W = eye.W, H = eye.H
    let breathe = 0
    GL.onEyeFrame = (project) => {
      if (!hud.classList.contains('on')) return
      breathe += 0.03
      const k = 1.18 + Math.sin(breathe) * 0.03
      const place = (el, x, y, ax = 0, ay = 0) => {
        const [px, py] = project(x, y)
        el.style.transform = `translate3d(${px}px, ${py}px, 0) translate(${ax}%, ${ay}%)`
      }
      place(cs.tl, -W * k, H * 1.5 * k, 0, 0); place(cs.tr, W * k, H * 1.5 * k, -100, 0)
      place(cs.bl, -W * k, -H * 1.5 * k, 0, -100); place(cs.br, W * k, -H * 1.5 * k, -100, -100)
      place(tags[0], -W * 1.1, H * 2.35, -40, -100); place(tags[1], W * 1.05, H * 2.35, -60, -100)
      place(tags[2], W * 1.25, -H * 1.75, -50, 0); place(tags[3], -W * 1.15, -H * 1.75, -50, 0)
    }
    const score = $('#hud-score'), pose = $('#hud-pose'), live = $('#hud-live')
    setInterval(() => {
      score.textContent = (0.76 + Math.random() * 0.06).toFixed(2)
      pose.textContent = `±${1 + Math.floor(Math.random() * 5)}°`
    }, 900)
    eye.st.onBlink = () => {
      live.textContent = 'BLINK ✓'
      tags[1].classList.add('flash')
      setTimeout(() => tags[1].classList.remove('flash'), 600)
    }
  }

  // ------------------------------------------------------------ guard simulator
  const sim = $('#sim')
  if (sim) initSim()
  function initSim() {
    const word = $('#sim-word'), line = $('#sim-line'), scoreEl = $('#sim-score'), verdict = $('#sim-verdict'), flag = $('#sim-flag')
    const fill = $('#sim-fill'), knob = $('#sim-knob'), log = $('#sim-log'), cd = $('#sim-cd'), cdNum = $('b', cd), cdLbl = $('span', cd)
    const chip = $('#sim-chip span')
    const lkWhy = $('#lk-why')
    // the orb's tick ring
    const ticks = $('.orb-ticks', sim)
    for (let i = 0; i < 60; i++) {
      const a = (i / 60) * Math.PI * 2, r1 = i % 5 ? 88 : 84, r2 = 94
      const l = document.createElementNS('http://www.w3.org/2000/svg', 'line')
      l.setAttribute('x1', 100 + Math.cos(a) * r1); l.setAttribute('y1', 100 + Math.sin(a) * r1)
      l.setAttribute('x2', 100 + Math.cos(a) * r2); l.setAttribute('y2', 100 + Math.sin(a) * r2)
      ticks.appendChild(l)
    }
    const pct = (s) => clamp((s - 0.4) / 0.5, 0, 1) * 100
    $('.mk.m1', sim).style.left = `${pct(0.66)}%`
    $('.mk.m2', sim).style.left = `${pct(0.69)}%`

    const WORDS = { owner: 'YOU', checking: 'CHECKING', away: 'AWAY', stranger: 'SOMEONE ELSE', locked: 'LOCKED' }
    const LINES = {
      owner: "You're at the screen. Sentra is watching your back.",
      checking: 'Someone is at the screen. Confirming it’s you.',
      away: "Nobody at the screen. Locking soon unless you're back.",
      stranger: "That's not you. Locking now.",
      locked: 'Windows is locked. Unlock as usual and Sentra resumes.',
      phone: 'Head down. Those frames are skipped; your seat is still occupied.',
    }
    const S = { scene: 'owner', onl: false, state: 'owner', score: 0.79, lost: 0, away: 0, strange: 0, onlT: 0, clearT: 0, shield: false, onlTimer: 0 }
    const stamp = () => new Date().toTimeString().slice(0, 8)
    const say = (txt, cls = '') => {
      const d = document.createElement('div')
      d.innerHTML = `<time>${stamp()}</time><span class="${cls}">${txt}</span>`
      log.appendChild(d)
      while (log.children.length > 6) log.firstChild.remove()
    }
    say('Guarding started', 'g')
    say('Owner confirmed · 0.79', 'g')

    const setState = (s) => {
      if (S.state === s) return
      S.state = s
      sim.dataset.state = s
      word.textContent = WORDS[s]
      line.textContent = S.scene === 'phone' && s === 'owner' ? LINES.phone : LINES[s]
      chip.textContent = s === 'locked' ? 'LOCKED' : 'GUARD'
    }
    const lock = (why) => {
      setState('locked')
      lkWhy.textContent = `Locked by Sentra · ${why}`
      say(`Windows locked · ${why}`, 'r')
      cd.classList.remove('on')
      S.shield = false; sim.classList.remove('shield')
    }
    const unlock = () => {
      S.scene = 'owner'; S.onl = false; S.lost = S.away = S.strange = 0; S.score = 0.79
      sim.dataset.scene = 'owner'; sim.classList.remove('onl')
      setState('checking')
      say('Windows unlocked · guarding resumes', 'g')
      setBtn('owner')
    }
    $('#lk-unlock').addEventListener('click', unlock)
    const btns = $$('.scn')
    const setBtn = (k) => btns.forEach((b) => b.classList.toggle('on', b.dataset.scn === k))
    btns.forEach((b) => b.addEventListener('click', () => {
      const k = b.dataset.scn
      if (S.state === 'locked') unlock()
      setBtn(k)
      clearTimeout(S.onlTimer)
      S.onl = false; sim.classList.remove('onl'); S.onlT = S.clearT = 0
      if (S.shield && k !== 'onlooker') { S.shield = false; sim.classList.remove('shield') }
      if (k === 'onlooker') {
        S.scene = 'owner'; S.onl = true; sim.classList.add('onl')
        say('Second face behind you', 'a')
        S.onlTimer = setTimeout(() => { S.onl = false; sim.classList.remove('onl') }, 5000)
      } else S.scene = k === 'away' ? 'none' : k
      sim.dataset.scene = S.scene
      if (k === 'away') say('Face lost · checking the seat', 'a')
      if (k === 'stranger') say('New face · scoring', 'a')
      if (k === 'phone') say('Head down · frame skipped, seat occupied', '')
      if (k === 'owner') say('Owner in view', 'g')
      line.textContent = S.scene === 'phone' ? LINES.phone : LINES[S.state]
    }))

    let last = performance.now()
    let shown = 0.79
    const tick = () => {
      const now = performance.now()
      const dt = Math.min((now - last) / 1000, 0.3)
      last = now
      if (S.state !== 'locked') {
        let cdLeft = 0, cdTotal = 0
        if (S.scene === 'owner' || S.scene === 'phone') {
          S.lost = S.away = S.strange = 0
          if (S.scene === 'owner') S.score = lerp(S.score, 0.79 + Math.sin(now / 900) * 0.025, 0.3)
          if (S.state !== 'owner') {
            if (S.score >= 0.69) { setState('owner'); say(`Owner confirmed · ${S.score.toFixed(2)}`, 'g') } else setState('checking')
          }
        } else if (S.scene === 'none') {
          S.lost += dt
          if (S.lost < 2) setState('checking')
          else {
            if (S.state !== 'away') say('Seat empty · locking in 10 s', 'a')
            setState('away')
            S.away += dt * 2
            cdLeft = 10 - S.away; cdTotal = 10
            if (S.away >= 10) lock('you walked away')
          }
        } else if (S.scene === 'stranger') {
          S.score = lerp(S.score, 0.58 + Math.sin(now / 700) * 0.015, 0.2)
          if (S.score >= 0.66) setState('checking')
          else {
            if (S.state !== 'stranger') say(`Not the owner · ${(Math.floor(S.score * 100) / 100).toFixed(2)} · locking in 3 s`, 'r')
            setState('stranger')
            S.strange += dt
            cdLeft = 3 - S.strange; cdTotal = 3
            if (S.strange >= 3) lock('someone else sat down')
          }
        }
        if (S.state !== 'locked' && cdTotal) {
          cd.classList.add('on')
          cdNum.textContent = Math.max(0, Math.ceil(cdLeft))
          cd.style.setProperty('--cd', (100 * (1 - cdLeft / cdTotal)).toFixed(1))
          cdLbl.textContent = S.scene === 'none' ? 'LOCKING · 2×' : 'LOCKING'
        } else cd.classList.remove('on')
        // onlooker → privacy shield
        if (S.onl && S.state !== 'locked') {
          S.onlT += dt; S.clearT = 0
          if (!S.shield && S.onlT >= 1.5) { S.shield = true; sim.classList.add('shield'); say('Privacy shield on', 'a') }
        } else {
          S.onlT = 0
          if (S.shield) { S.clearT += dt; if (S.clearT >= 1) { S.shield = false; sim.classList.remove('shield'); say('Onlooker gone · shield off', 'g') } }
        }
      }
      // readouts
      const scored = S.scene === 'owner' || S.scene === 'stranger'
      if (scored) shown = S.score
      scoreEl.textContent = S.scene === 'none' ? '—' : shown.toFixed(2)
      verdict.textContent = S.scene === 'phone' ? 'Not scored' : S.scene === 'none' ? 'No face' : shown >= 0.69 ? "That's you" : shown < 0.66 ? "Doesn't match you" : 'Checking'
      flag.textContent = S.scene === 'phone' ? 'HEAD DOWN · SKIPPED' : S.scene === 'none' ? 'NO FACE' : 'EYES ONLY'
      const w = `${pct(S.scene === 'none' ? 0.4 : shown).toFixed(1)}%`
      fill.style.setProperty('--w', w); knob.style.setProperty('--w', w)
    }
    setInterval(tick, 100)
    tick()

    // lock-screen clock
    const clock = () => {
      const d = new Date()
      $('#lk-time').textContent = d.toTimeString().slice(0, 5)
      $('#lk-date').textContent = d.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
    }
    clock(); setInterval(clock, 10000)

    // the monitor leans toward the pointer
    const stage = $('#sim-stage'), mon = $('#monitor')
    if (fine && !reduce) {
      stage.addEventListener('pointermove', (e) => {
        const r = stage.getBoundingClientRect()
        mon.style.setProperty('--ry', `${((e.clientX - r.left) / r.width - 0.5) * 10}deg`)
        mon.style.setProperty('--rx', `${(0.5 - (e.clientY - r.top) / r.height) * 7}deg`)
      })
      stage.addEventListener('pointerleave', () => { mon.style.removeProperty('--ry'); mon.style.removeProperty('--rx') })
    }
    if (innerWidth < 1080) { mon.style.setProperty('--ry', '0deg'); mon.style.setProperty('--rx', '0deg') }
  }

  // ------------------------------------------------------------ pipeline scroll
  const steps = $$('.pstep')
  const tag = $('#pipe-tag'), dots = $$('#pipe-dots i')
  let lastStep = -1
  function pipeScroll() {
    if (!steps.length) return
    const phone = innerWidth <= 760
    let p = 0
    if (phone) {
      // the cards are stacked in a sticky box: progress through the tall section picks the card
      const pipe = steps[0].closest('.pipe'), box = steps[0].parentElement, vis = $('.pipe-visual')
      const r = pipe.getBoundingClientRect()
      const range = r.height - vis.offsetHeight - box.offsetHeight - 40
      p = Math.min(Math.max((58 - r.top) / range, 0), 1) * (steps.length - 1)
      p = Math.min(steps.length - 1, Math.max(0, p * 1.12 - 0.15))
      if (GL.pipe) GL.pipe.set(p)
      const k = Math.round(p)
      steps.forEach((s, i) => { s.style.zIndex = i; s.classList.toggle('past', i < k - 1); s.classList.toggle('prev', i === k - 1) })
      return pipeMark(k)
    }
    const vc = innerHeight * 0.5
    const cs = steps.map((s) => { const r = s.getBoundingClientRect(); return r.top + r.height / 2 })
    if (vc <= cs[0]) p = 0
    else if (vc >= cs[cs.length - 1]) p = cs.length - 1
    else for (let i = 0; i < cs.length - 1; i++) if (vc >= cs[i] && vc < cs[i + 1]) { p = i + (vc - cs[i]) / (cs[i + 1] - cs[i]); break }
    if (GL.pipe) GL.pipe.set(p)
    pipeMark(Math.round(p))
  }
  function pipeMark(k) {
    if (k !== lastStep) {
      lastStep = k
      steps.forEach((s, i) => s.classList.toggle('act', i === k))
      dots.forEach((d, i) => d.classList.toggle('on', i === k))
      $('b', tag).textContent = String(k + 1).padStart(2, '0')
      const sp = $('span', tag)
      sp.dataset.final = steps[k].dataset.tag
      scramble(sp, 400)
    }
  }
  onScroll()

  // ------------------------------------------------------------ BioHash vault demo
  const cv = $('#bits')
  if (cv) initVault()
  function initVault() {
    const ctx = cv.getContext('2d')
    const N = 32, CELL = cv.width / N
    let seed = 41
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const make = () => Array.from({ length: 1024 }, () => rnd() > 0.5)
    let tpl = make()
    let probe = null        // bits being compared
    let sweep = 1           // 0..1 reveal of the comparison
    let mode = 'idle'
    let t0 = 0
    const scoreEl = $('#vc-score'), msg = $('#vc-msg'), idEl = $('#vc-id')
    const C = { on: '#2FF5B9', off: '#1a1f28', red: '#FF4D5E', dim: '#0f2a22' }
    let row = 0
    const draw = (now) => {
      ctx.clearRect(0, 0, cv.width, cv.height)
      const sweepRow = sweep * (N + 2) - 1
      let agree = 0, seen = 0
      for (let i = 0; i < 1024; i++) {
        const x = i % N, y = (i / N) | 0
        let col = tpl[i] ? C.on : C.off, a = tpl[i] ? 0.7 : 1
        if (mode === 'idle' && tpl[i] && Math.abs(y - row) < 1.5) a = 1
        if (probe && y < sweepRow) {
          seen++
          const same = probe[i] === tpl[i]
          if (same) agree++
          col = same ? (probe[i] ? C.on : C.off) : C.red
          a = same ? (probe[i] ? 0.55 : 1) : 1
        }
        const near = probe && Math.abs(y - sweepRow) < 1
        ctx.globalAlpha = near ? 1 : a
        ctx.fillStyle = near ? '#E9FFF7' : col
        const pad = 2.2
        ctx.beginPath()
        if (ctx.roundRect) ctx.roundRect(x * CELL + pad, y * CELL + pad, CELL - pad * 2, CELL - pad * 2, 3)
        else ctx.rect(x * CELL + pad, y * CELL + pad, CELL - pad * 2, CELL - pad * 2)
        ctx.fill()
      }
      ctx.globalAlpha = 1
      if (probe && seen) scoreEl.textContent = (agree / seen).toFixed(2)
      if (mode === 'idle') row = (now / 80) % (N + 8) - 4
    }
    let visible = false
    new IntersectionObserver(([e]) => { visible = e.isIntersecting }).observe(cv)
    const loop = (now) => {
      requestAnimationFrame(loop)
      if (!visible && sweep >= 1) return
      if (sweep < 1) sweep = clamp((now - t0) / 1100, 0, 1)
      draw(now)
    }
    requestAnimationFrame(loop)

    const flip = (src, share) => src.map((b) => (rnd() < share ? !b : b))
    const run = (kind) => {
      t0 = performance.now(); sweep = reduce ? 1 : 0; mode = 'cmp'
      scoreEl.className = ''
      if (kind === 'you') probe = flip(tpl, 0.21)
      if (kind === 'stranger') probe = flip(tpl, 0.42)
      if (kind === 'revoke') {
        const old = tpl
        tpl = make(); probe = old
        idEl.textContent = `KEY #${Math.floor(rnd() * 0xffff).toString(16).toUpperCase().padStart(4, '0')}`
        scramble(idEl, 500)
      }
      const agree = probe.filter((b, i) => b === tpl[i]).length / 1024
      setTimeout(() => {
        scoreEl.textContent = agree.toFixed(2)
        if (kind === 'you') { scoreEl.className = 'g'; msg.innerHTML = `<b>${Math.round(agree * 100)}% of bits agree.</b> Above 0.69, so it’s you. Red bits are normal noise between two looks.` }
        if (kind === 'stranger') { scoreEl.className = 'r'; msg.innerHTML = `<b>Only ${Math.round(agree * 100)}% agree.</b> Below 0.66, so it’s someone else. Sentra locks in about 3 seconds.` }
        if (kind === 'revoke') { scoreEl.className = 'a'; msg.innerHTML = `<b>New PIN, new code.</b> The old one now agrees on just ${Math.round(agree * 100)}% of bits, the same as a random stranger. A stolen copy is useless.` }
      }, reduce ? 0 : 1150)
    }
    $$('.vc-btns button').forEach((b) => b.addEventListener('click', () => run(b.dataset.v)))
  }
})()
