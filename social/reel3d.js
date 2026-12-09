/* 3D fly-throughs for Reels: a low-poly world built along the real route (turbines at sea or a gas platform, pipes,
   a power station, pylons and cables, a substation and a street), with the camera flying along it. Loaded into the page
   only when a Reel is drawn, after three.js (social/vendor/three.js). Reel3D.journey(c, s, t, B, step) draws the frame
   for story time t onto the 2D canvas c and returns true; it returns false when it can't, so the flat map is used. */
(function () {
  const T = window.THREE;
  if (!T) return;
  const W = 1080, H = 1920;
  let renderer = null, world = null;

  function rng(seed) { let a = seed >>> 0; return () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  const ease = (x) => { x = Math.max(0, Math.min(1, x)); return x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
  const clamp01 = (x) => Math.max(0, Math.min(1, x));
  const mat = (color, extra) => new T.MeshStandardMaterial({ color, flatShading: true, roughness: .85, metalness: .05, ...(extra || {}) });
  const glow = (color) => new T.MeshBasicMaterial({ color, transparent: true, opacity: .9, blending: T.AdditiveBlending, depthWrite: false, toneMapped: false });

  /* the sky: a big sphere painted with a sunset gradient from a small canvas */
  function sky(top, mid, horizon) {
    const cv = document.createElement('canvas'); cv.width = 4; cv.height = 256;
    const g = cv.getContext('2d'), gr = g.createLinearGradient(0, 0, 0, 256);
    gr.addColorStop(0, top); gr.addColorStop(.38, mid); gr.addColorStop(.5, horizon); gr.addColorStop(1, horizon);
    g.fillStyle = gr; g.fillRect(0, 0, 4, 256);
    const tex = new T.CanvasTexture(cv); tex.colorSpace = T.SRGBColorSpace;
    return new T.Mesh(new T.SphereGeometry(4000, 24, 16), new T.MeshBasicMaterial({ map: tex, side: T.BackSide, fog: false, depthWrite: false }));
  }

  function turbine(r) {
    const g = new T.Group(), white = mat(0xe9eef2);
    const tower = new T.Mesh(new T.CylinderGeometry(.55, 1, 26, 8), white); tower.position.y = 13; g.add(tower);
    const nac = new T.Mesh(new T.BoxGeometry(1.6, 1.6, 4), white); nac.position.set(0, 26.5, -.6); g.add(nac);
    const hub = new T.Group(); hub.position.set(0, 26.5, 1.6); g.add(hub);
    for (let k = 0; k < 3; k++) { const b = new T.Mesh(new T.BoxGeometry(.9, 15, .3), white); b.position.y = 7.5; const arm = new T.Group(); arm.rotation.z = k * Math.PI * 2 / 3; arm.add(b); hub.add(arm); }
    g.userData.hub = hub; g.userData.phase = r() * 6;
    return g;
  }

  function pylon() {
    const g = new T.Group(), steel = mat(0x9aa3ab);
    const body = new T.Mesh(new T.CylinderGeometry(.5, 3.2, 30, 4, 1, true), steel); body.position.y = 15; body.rotation.y = Math.PI / 4; g.add(body);
    [[22, 9], [26, 7.5], [29.5, 5.5]].forEach(([y, w]) => { const a = new T.Mesh(new T.BoxGeometry(w * 2, .5, .6), steel); a.position.y = y; g.add(a); });
    const top = new T.Mesh(new T.ConeGeometry(.6, 3, 4), steel); top.position.y = 31.5; g.add(top);
    return g;
  }

  function house(r, lit) {
    const g = new T.Group(), wall = mat([0xd8c3a5, 0xc9a98a, 0xe3d6c2, 0xb88f6f][Math.floor(r() * 4)]), roof = mat([0x8a4b3c, 0x5d5f66, 0x6e3d33][Math.floor(r() * 3)]);
    const w = 4 + r() * 2, d = 5 + r() * 2, h = 3.6 + r() * 1.5;
    const b = new T.Mesh(new T.BoxGeometry(w, h, d), wall); b.position.y = h / 2; g.add(b);
    const rf = new T.Mesh(new T.CylinderGeometry(0, w * .75, 2.4, 4, 1), roof); rf.position.y = h + 1.2; rf.rotation.y = Math.PI / 4; rf.scale.z = d / w; g.add(rf);
    const win = new T.Mesh(new T.PlaneGeometry(1.1, 1.1), lit ? glow(0xffd27a) : mat(0x2a3440)); win.position.set(-w / 4, h * .55, d / 2 + .02); g.add(win);
    const win2 = win.clone(); win2.position.x = w / 4; g.add(win2);
    return g;
  }

  function powerStation() {
    const g = new T.Group(), concrete = mat(0xb9b4aa), dark = mat(0x6f6a62);
    const hall = new T.Mesh(new T.BoxGeometry(30, 12, 16), concrete); hall.position.set(0, 6, 0); g.add(hall);
    const pts = []; for (let k = 0; k <= 10; k++) { const y = k / 10; pts.push(new T.Vector2(7 - 3.2 * Math.sin(y * Math.PI * .85), y * 26)); }
    [-14, 14].forEach((x) => { const tw = new T.Mesh(new T.LatheGeometry(pts, 18), concrete); tw.position.set(x, 0, -22); g.add(tw); });
    const chim = new T.Mesh(new T.CylinderGeometry(1.2, 1.8, 40, 10), dark); chim.position.set(10, 20, 6); g.add(chim);
    const steam = []; const sm = new T.MeshStandardMaterial({ color: 0xffffff, transparent: true, opacity: .55, flatShading: true, depthWrite: false });
    for (let k = 0; k < 14; k++) { const p = new T.Mesh(new T.IcosahedronGeometry(3.5, 0), sm.clone()); p.userData.k = k; p.userData.x = k % 2 ? 14 : -14; g.add(p); steam.push(p); }
    g.userData.steam = steam;
    return g;
  }

  function platform() {
    const g = new T.Group(), steel = mat(0x8c939b), deck = mat(0xd4a64a);
    [[-4, -4], [4, -4], [-4, 4], [4, 4]].forEach(([x, z]) => { const l = new T.Mesh(new T.CylinderGeometry(.7, .9, 18, 6), steel); l.position.set(x, 3, z); g.add(l); });
    const d = new T.Mesh(new T.BoxGeometry(14, 2, 14), deck); d.position.y = 12; g.add(d);
    const box = new T.Mesh(new T.BoxGeometry(7, 5, 7), mat(0xe8e2d4)); box.position.set(-2, 15.5, -2); g.add(box);
    const boom = new T.Mesh(new T.CylinderGeometry(.3, .4, 16, 6), steel); boom.position.set(8, 18, 4); boom.rotation.z = -.9; g.add(boom);
    const flame = new T.Mesh(new T.ConeGeometry(1.4, 4.5, 8), glow(0xff8a30)); flame.position.set(14.5, 23, 4); g.add(flame); g.userData.flame = flame;
    return g;
  }

  /* build the world for one journey. Map points are km on a flat map; the route is squeezed to about 900 units so the
     trip fits a Reel, while the things along it stay at a size you can see */
  function build(j, look) {
    const scene = new T.Scene(), r = rng(j.city.length * 977 + j.miles.reduce((a, b) => a + b, 0));
    const gas = j.fuel === 'gas', all = j.legs.flat();
    let len = 0; for (let k = 1; k < all.length; k++) len += Math.hypot(all[k][0] - all[k - 1][0], all[k][1] - all[k - 1][1]);
    const k = 900 / Math.max(len, 1), o = all[0];
    const to3 = (p) => new T.Vector3((p[0] - o[0]) * k, 0, (p[1] - o[1]) * k);
    const thin = (pts) => { const out = [pts[0]]; for (const p of pts.slice(1)) if (Math.hypot(p[0] - out[out.length - 1][0], p[1] - out[out.length - 1][1]) * k > 18) out.push(p); if (out[out.length - 1] !== pts[pts.length - 1]) out.push(pts[pts.length - 1]); return out.length > 1 ? out : [pts[0], pts[pts.length - 1]]; };
    const legs = j.legs.map((pts) => new T.CatmullRomCurve3(thin(pts).map(to3), false, 'centripetal', .3));
    const route = legs[legs.length - 1]; /* the power lines: the last leg */
    const seaLine = gas ? legs[0] : null, start = to3(all[0]), coastAt = gas ? null : .18;

    scene.background = new T.Color(look.horizon);
    scene.fog = new T.Fog(look.horizon, 350, 2600);
    scene.add(sky(look.top, look.mid, look.horizon));
    scene.add(new T.HemisphereLight(0xfff1dd, 0x34405a, 1.6));
    const sun = new T.DirectionalLight(0xffc48a, 2.4); sun.position.set(-400, 160, -600); scene.add(sun);

    /* the ground: fields that roll a little, sinking below the sea near the start of the trip */
    const seaPts = gas ? seaLine.getSpacedPoints(60) : route.getSpacedPoints(80).slice(0, Math.round(80 * coastAt) + 1);
    const ground = new T.PlaneGeometry(3600, 3600, 160, 160); ground.rotateX(-Math.PI / 2);
    const pos = ground.attributes.position, cols = [], field = [new T.Color(0x5f8f3a), new T.Color(0x7aa24a), new T.Color(0x93a84f), new T.Color(0x4f7d36), new T.Color(0xb3a45a)];
    const centre = route.getPoint(.5); ground.translate(centre.x, 0, centre.z);
    for (let n = 0; n < pos.count; n++) {
      const x = pos.getX(n), z = pos.getZ(n);
      let dSea = Infinity; for (const q of seaPts) dSea = Math.min(dSea, Math.hypot(q.x - x, q.z - z));
      const hills = Math.sin(x * .013) * Math.cos(z * .011) * 6 + Math.sin(x * .041 + z * .033) * 2;
      const seaDepth = gas ? Math.max(0, 140 - dSea) / 140 : Math.max(0, 230 - Math.hypot(start.x - x, start.z - z) * 1.0 - Math.max(0, dSea - 60)) / 230;
      const land = 4 + hills * .45; /* always above the water, so only the real sea is sea */
      pos.setY(n, seaDepth > 0 ? -12 * seaDepth + land * (1 - seaDepth) : land);
      const c = field[Math.floor(Math.abs(Math.sin(Math.floor(x / 40) * 12.9898 + Math.floor(z / 40) * 78.233) * 43758.5) % field.length)];
      cols.push(c.r, c.g, c.b);
    }
    ground.setAttribute('color', new T.Float32BufferAttribute(cols, 3)); ground.computeVertexNormals();
    scene.add(new T.Mesh(ground, new T.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 1 })));
    const sea = new T.Mesh(new T.PlaneGeometry(4000, 4000), new T.MeshStandardMaterial({ color: 0x1f5f86, roughness: .35, metalness: .2, transparent: true, opacity: .92 }));
    sea.rotation.x = -Math.PI / 2; sea.position.y = -1.2; scene.add(sea);

    const anim = { turbines: [], pulses: [], flames: [], steam: [] };
    if (gas) {
      const pf = platform(); pf.position.copy(start); scene.add(pf); anim.flames.push(pf.userData.flame);
      const pipeMat = mat(0xd98c3a, { metalness: .4, roughness: .5 });
      [legs[0], legs[1]].forEach((c, n) => { const tube = new T.Mesh(new T.TubeGeometry(c, 200, 1.1, 8, false), pipeMat); tube.position.y = n ? .8 : -.4; scene.add(tube); });
      const term = legs[0].getPoint(1); [[0, 0], [7, 3], [-6, 5]].forEach(([dx, dz]) => { const tank = new T.Mesh(new T.CylinderGeometry(2.6, 2.6, 4, 16), mat(0xe5e2da)); tank.position.set(term.x + dx, 3, term.z + dz); scene.add(tank); });
      const ps = powerStation(), at = legs[1].getPoint(1); ps.position.set(at.x, 0, at.z); ps.lookAt(route.getPoint(.03).setY(0)); scene.add(ps); anim.steam = ps.userData.steam; anim.station = ps;
    } else {
      for (let a = 0; a < 5; a++) for (let b = 0; b < 4; b++) { const tb = turbine(r); tb.position.set(start.x + (a - 2) * 26 + (b % 2) * 13, -1, start.z + (b - 1.5) * 30); tb.rotation.y = -.6; scene.add(tb); anim.turbines.push(tb); }
    }

    /* pylons and three cables a side along the power line, with pulses of light racing down them */
    const L = route.getLength(), every = 34, n = Math.max(2, Math.floor(L / every)), tops = [];
    for (let q = 0; q <= n; q++) {
      const u = q / n, p = route.getPointAt(u), tan = route.getTangentAt(u);
      const py = pylon(); py.position.set(p.x, 0, p.z); py.rotation.y = Math.atan2(tan.x, tan.z); scene.add(py);
      const side = new T.Vector3(tan.z, 0, -tan.x).normalize();
      tops.push([-1, 1].flatMap((sgn) => [[22, 9], [26, 7.5], [29.5, 5.5]].map(([y, w]) => p.clone().add(side.clone().multiplyScalar(sgn * w)).setY(y))));
    }
    const cableMat = new T.LineBasicMaterial({ color: 0x2b2f36, transparent: true, opacity: .8 }), wires = [];
    for (let w = 0; w < 6; w++) {
      const pts = [];
      for (let q = 0; q < n; q++) { const a = tops[q][w], b = tops[q + 1][w]; for (let s2 = 0; s2 < 8; s2++) { const f = s2 / 8; const v = a.clone().lerp(b, f); v.y -= Math.sin(f * Math.PI) * 3.2; pts.push(v); } }
      pts.push(tops[n][w]);
      const curve = new T.CatmullRomCurve3(pts); wires.push(curve);
      scene.add(new T.Line(new T.BufferGeometry().setFromPoints(curve.getSpacedPoints(n * 10)), cableMat));
    }
    const pulseMat = glow(0x20d890);
    for (let w = 0; w < 6; w++) for (let q = 0; q < 5; q++) { const m = new T.Mesh(new T.SphereGeometry(.9, 10, 8), pulseMat); m.userData = { w, q }; scene.add(m); anim.pulses.push(m); }

    /* the substation and the street at the end of the line */
    const endP = route.getPointAt(1), endT = route.getTangentAt(1);
    const sub = new T.Group(); [[0, 0], [8, 0], [-8, 0], [0, 9], [8, 9]].forEach(([x, z]) => { const tr = new T.Mesh(new T.BoxGeometry(4.5, 5, 3.5), mat(0x7c858d)); tr.position.set(x, 2.5, z); sub.add(tr); });
    const fence = new T.Mesh(new T.BoxGeometry(30, 3, 26), new T.MeshBasicMaterial({ color: 0x9aa3ab, wireframe: true })); fence.position.set(0, 1.5, 4); sub.add(fence);
    sub.position.copy(endP).add(endT.clone().multiplyScalar(18)).setY(0); scene.add(sub);
    const street = endP.clone().add(endT.clone().multiplyScalar(70)).setY(0), houses = [];
    const across = new T.Vector3(endT.z, 0, -endT.x).normalize();
    for (let a = -5; a <= 5; a++) for (let b = -2; b <= 2; b++) {
      if (b === 0) continue;
      const hs = house(r, r() < .6); hs.position.copy(street).add(across.clone().multiplyScalar(a * 9)).add(endT.clone().multiplyScalar(b * 14 + (r() - .5) * 2));
      hs.lookAt(hs.position.clone().add(endT.clone().multiplyScalar(-Math.sign(b))).setY(0)); scene.add(hs); houses.push(hs);
    }
    const hero = houses.find((hs) => hs.position.distanceTo(street) < 16) || houses[0];
    const glowBall = new T.Mesh(new T.SphereGeometry(2.4, 16, 12), glow(0xffd27a)); glowBall.position.copy(hero.position).setY(3); scene.add(glowBall);

    return { scene, legs, route, wires, anim, start, gas, hero, street, sub, endP };
  }

  function look(DK) {
    const night = /^#0|^#1|rgb\(1|rgb\(2/i.test(String(DK.bg0 || ''));
    return night ? { top: '#141a33', mid: '#3a3560', horizon: '#e7936a' } : { top: '#5a7fb8', mid: '#9db9da', horizon: '#f4c690' };
  }

  /* where the camera is at story time t (in beats): orbit the start, chase along the pipes and cables, land on the street */
  function camera(wd, b, end) {
    const cam = new T.Vector3(), at = new T.Vector3(), gas = wd.gas;
    /* follow a point along a curve; "zoom" runs 0 (close behind it) to 1 (high and wide, the whole stretch in view) */
    const chase = (curve, u, zoom) => {
      u = clamp01(u); const p = curve.getPointAt(u), tan = curve.getTangentAt(u), s = new T.Vector3(tan.z, 0, -tan.x).normalize();
      const back = 60 + zoom * 260, up = 34 + zoom * 300, side = 26 + zoom * 120;
      cam.copy(p).add(tan.clone().multiplyScalar(-back)).add(s.multiplyScalar(side)).setY(up);
      at.copy(curve.getPointAt(clamp01(u + .04 + zoom * .12))).setY(8 + (1 - zoom) * 12);
    };
    const swoop = (f) => Math.pow(Math.cos(f * Math.PI * 2) * .5 + .5, 1.6); /* wide at both ends of a stretch, close in the middle */
    if (b < 3) { /* the opening: high over the start, sinking towards it */
      const f = ease(b / 3), a = -.9 + b * .1, rr = 420 - f * 250; cam.set(wd.start.x + Math.cos(a) * rr, 300 - f * 230, wd.start.z + Math.sin(a) * rr); at.copy(wd.start).setY(10);
    } else if (!gas && b < 8) { /* in among the turbines, blades turning, then lifting away */
      const f = (b - 3) / 5, a = .2 + f * 1.1, rr = 75 + 40 * Math.sin(f * Math.PI); cam.set(wd.start.x + Math.cos(a) * rr, 26 + 60 * f * f, wd.start.z + Math.sin(a) * rr); at.copy(wd.start).setY(20);
    } else if (gas && b < 15) { /* along the pipes: under the sea, then across the land */
      const leg = b < 9 ? 0 : 1, f = leg ? (b - 9) / 6 : (b - 3) / 6; chase(wd.legs[leg], ease(f), swoop(f) * .8);
    } else if (gas && b < 18) { /* round the power station, steam rising, pulling out */
      const p = wd.legs[1].getPoint(1), f = (b - 15) / 3, a = f * 1.3; cam.set(p.x + Math.cos(a) * (110 + 120 * f), 45 + 140 * f, p.z + Math.sin(a) * (110 + 120 * f)); at.copy(p).setY(14);
    } else if (b < (gas ? 24 : 20)) { /* down the power line: high and wide, dive to the cables, climb out again */
      const from = gas ? 18 : 8, to = gas ? 24 : 20, f = (b - from) / (to - from); chase(wd.route, ease(f) * .96, swoop(f));
    } else { /* down over the substation to the street and one lit window */
      const from = gas ? 24 : 20, f = ease(clamp01((b - from) / 4));
      cam.copy(wd.endP).lerp(wd.street, f).add(new T.Vector3(90 - f * 60, 160 - f * 130, 90 - f * 55)); at.copy(wd.hero.position).setY(3);
    }
    return { cam, at };
  }

  window.Reel3D = {
    journey(c, s, t, B, DK) {
      try {
        const j = s.journey;
        if (!j) return false;
        if (!renderer) {
          renderer = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
          renderer.setSize(W, H, false); renderer.outputColorSpace = T.SRGBColorSpace; renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
        }
        const key = `${j.city}|${j.fuel}|${j.st.short}|${s.style}`;
        if (!world || world.key !== key) { world = build(j, look(DK || {})); world.key = key; world.camera = new T.PerspectiveCamera(72, W / H, .5, 6000); /* wide: a tall phone frame needs it to see anything side to side */ }
        const b = t / B, end = j.fuel === 'gas' ? 27 : 24, wd = world;
        wd.anim.turbines.forEach((tb) => { tb.userData.hub.rotation.z = -(t * 1.6 + tb.userData.phase); });
        wd.anim.flames.forEach((f) => { f.scale.set(1, 1 + .25 * Math.sin(t * 13), 1); });
        wd.anim.steam.forEach((p) => { const k = p.userData.k, life = ((t * .25 + k / 14) % 1); p.position.set(p.userData.x + Math.sin(k) * 3, 26 + life * 40, -22 + Math.cos(k * 1.7) * 3); p.scale.setScalar(.6 + life * 2.2); p.material.opacity = .55 * (1 - life); });
        const live = b >= (j.fuel === 'gas' ? 18 : 8);
        wd.anim.pulses.forEach((m) => { const u = ((t * .16 + m.userData.q / 5 + m.userData.w * .07) % 1); m.visible = live; if (live) m.position.copy(wd.wires[m.userData.w].getPointAt(u)); });
        const { cam, at } = camera(wd, b, end);
        wd.camera.position.copy(cam); wd.camera.lookAt(at);
        renderer.render(wd.scene, wd.camera);
        c.drawImage(renderer.domElement, 0, 0, W, H);
        return true;
      } catch (e) {
        console.error('Reel3D failed', e);
        return false;
      }
    },
  };
})();
