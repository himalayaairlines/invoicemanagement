import { useEffect, useRef } from "react";
import * as THREE from "three";
import cloudsUrl from "../assets/globe/clouds.jpg";
import bumpUrl from "../assets/globe/earth-bump.jpg";
import dayUrl from "../assets/globe/earth-day.jpg";
import nightUrl from "../assets/globe/earth-night.jpg";
import waterUrl from "../assets/globe/earth-water.jpg";
import planeUrl from "../assets/globe/h9-a320.png";

/* The Earth (NASA Blue Marble imagery: day side, city lights on the night side, clouds and the shine of the sea),
   with Kathmandu and the stations: each a pillar of light as tall as its invoices and coloured by its state, and a
   Himalaya Airlines A320 flying out to each station and back. Drag to turn it; click a pillar to open the station. */

export type GlobeStation = { code: string; level: string; invoices: number };

const AIRPORTS: Record<string, [number, number]> = {
  KTM: [27.70, 85.36], DOH: [25.27, 51.61], DXB: [25.25, 55.36], KUL: [2.74, 101.71], DMM: [26.47, 49.80], DAC: [23.84, 90.40],
  RUH: [24.96, 46.70], JED: [21.68, 39.16], MED: [24.55, 39.70], BKK: [13.69, 100.75], DEL: [28.56, 77.10], BOM: [19.09, 72.87],
  CCU: [22.65, 88.45], CAN: [23.39, 113.30], PEK: [40.08, 116.58], PVG: [31.14, 121.81], HKG: [22.31, 113.91], SIN: [1.36, 103.99],
  ICN: [37.46, 126.44], NRT: [35.77, 140.39], KWI: [29.24, 47.97], BAH: [26.27, 50.63], MCT: [23.59, 58.28], AUH: [24.43, 54.65],
  SHJ: [25.33, 55.52], LHR: [51.47, -0.45], IST: [41.26, 28.74], CMB: [7.18, 79.88], MLE: [4.19, 73.53], KMG: [25.10, 102.93],
  CTU: [30.58, 103.95], LXA: [29.30, 90.91], PKR: [28.20, 83.98], BWA: [27.51, 83.42], BIR: [26.48, 87.26],
};
const LEVEL: Record<string, number> = { red: 0xff5a5f, amber: 0xffb547, green: 0x3ddc97, grey: 0xb8c3d6 };
const R = 1;

function toVec(lat: number, lon: number, r = R) {
  const phi = (90 - lat) * Math.PI / 180, theta = (lon + 180) * Math.PI / 180;
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
}

function label(text: string, color: string) {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 48;
  const g = c.getContext("2d")!;
  g.font = "700 30px Bahnschrift, 'Segoe UI', sans-serif";
  g.textAlign = "center"; g.textBaseline = "middle";
  g.shadowColor = "rgba(0,0,0,.85)"; g.shadowBlur = 6;
  g.fillStyle = color; g.fillText(text, 64, 26);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, transparent: true, depthWrite: false }));
  s.scale.set(0.16, 0.06, 1);
  return s;
}

const EARTH_VS = `
  varying vec2 vUv; varying vec3 vN; varying vec3 vView;
  void main() {
    vUv = uv;
    vN = normalize(mat3(modelMatrix) * normal);
    vec4 wp = modelMatrix * vec4(position, 1.0);
    vView = normalize(cameraPosition - wp.xyz);
    gl_Position = projectionMatrix * viewMatrix * wp;
  }`;
const EARTH_FS = `
  uniform sampler2D day; uniform sampler2D night; uniform sampler2D water; uniform sampler2D bump;
  uniform vec3 sun;
  varying vec2 vUv; varying vec3 vN; varying vec3 vView;
  void main() {
    vec3 n = normalize(vN);
    // a light touch of relief from the bump map
    float h = texture2D(bump, vUv).r;
    float l = dot(n, sun);
    float dayAmt = smoothstep(-0.18, 0.28, l);
    vec3 d = texture2D(day, vUv).rgb;
    vec3 lit = d * (0.18 + 1.05 * max(l, 0.0)) * (0.92 + 0.16 * h);
    vec3 nightCol = texture2D(night, vUv).rgb * vec3(1.0, 0.82, 0.55) * 1.6 + d * 0.035;
    vec3 col = mix(nightCol, lit, dayAmt);
    float w = texture2D(water, vUv).r;
    vec3 r = reflect(-sun, n);
    col += vec3(0.55, 0.7, 1.0) * pow(max(dot(r, normalize(vView)), 0.0), 28.0) * w * 0.55 * dayAmt;
    float rim = pow(1.0 - max(dot(n, normalize(vView)), 0.0), 3.0);
    col += vec3(0.30, 0.55, 1.0) * rim * 0.55;
    gl_FragColor = vec4(col, 1.0);
  }`;

export default function Globe3D({ stations, onPick }: { stations: GlobeStation[]; onPick?: (code: string) => void }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = host.current!;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      el.dataset.nowebgl = "1";
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
    camera.position.set(0, 0.5, 3.4);
    camera.lookAt(0, 0.05, 0);
    const world = new THREE.Group();
    scene.add(world);

    const loader = new THREE.TextureLoader();
    const tex = (url: string, color = true) => {
      const t = loader.load(url);
      if (color) t.colorSpace = THREE.SRGBColorSpace;
      t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      return t;
    };
    const sun = new THREE.Vector3(-0.9, 0.55, 0.95).normalize();
    const earthMat = new THREE.ShaderMaterial({
      uniforms: { day: { value: tex(dayUrl) }, night: { value: tex(nightUrl) }, water: { value: tex(waterUrl, false) },
        bump: { value: tex(bumpUrl, false) }, sun: { value: sun } },
      vertexShader: EARTH_VS, fragmentShader: EARTH_FS,
    });
    const earth = new THREE.Mesh(new THREE.SphereGeometry(R, 96, 96), earthMat);
    world.add(earth);
    const cloudTex = tex(cloudsUrl, false);
    const clouds = new THREE.Mesh(new THREE.SphereGeometry(R * 1.012, 96, 96), new THREE.MeshLambertMaterial({
      color: 0xffffff, alphaMap: cloudTex, transparent: true, opacity: 0.75, depthWrite: false }));
    world.add(clouds);
    scene.add(new THREE.AmbientLight(0xffffff, 0.35));
    const sunLight = new THREE.DirectionalLight(0xffffff, 1.6);
    sunLight.position.copy(sun.clone().multiplyScalar(5));
    scene.add(sunLight);
    const halo = new THREE.Mesh(new THREE.SphereGeometry(R * 1.13, 64, 64), new THREE.ShaderMaterial({
      transparent: true, side: THREE.BackSide, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: "varying vec3 n; void main(){ n = normalize(normalMatrix*normal); gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }",
      fragmentShader: "varying vec3 n; void main(){ float i = pow(0.68 - dot(n, vec3(0.0,0.0,1.0)), 3.2); gl_FragColor = vec4(0.32,0.58,1.0,1.0)*i*1.4; }",
    }));
    scene.add(halo);
    // stars
    const starPos = new Float32Array(1400 * 3);
    for (let i = 0; i < 1400; i++) {
      const v = new THREE.Vector3().randomDirection().multiplyScalar(30 + Math.random() * 20);
      starPos.set([v.x, v.y, v.z], i * 3);
    }
    const starGeo = new THREE.BufferGeometry(); starGeo.setAttribute("position", new THREE.BufferAttribute(starPos, 3));
    scene.add(new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0xffffff, size: 0.07, transparent: true, opacity: 0.75 })));

    // the aircraft: the photo faces left; a second copy is mirrored for flights heading right on screen
    const planeTex = tex(planeUrl);
    const planeTexR = planeTex.clone(); planeTexR.wrapS = THREE.RepeatWrapping; planeTexR.repeat.x = -1; planeTexR.offset.x = 1;
    planeTexR.needsUpdate = true;

    const hub = AIRPORTS.KTM;
    const hubV = toVec(hub[0], hub[1]);
    const maxInv = Math.max(1, ...stations.map((s) => s.invoices));
    type Flight = { curve: THREE.QuadraticBezierCurve3; sprite: THREE.Sprite; mat: THREE.SpriteMaterial; t: number; dir: 1 | -1; speed: number; pause: number };
    const flights: Flight[] = [];
    const pickables: THREE.Object3D[] = [];
    const hubMark = new THREE.Mesh(new THREE.SphereGeometry(0.022, 16, 16), new THREE.MeshBasicMaterial({ color: 0xffd36e }));
    hubMark.position.copy(hubV.clone().multiplyScalar(1.002)); world.add(hubMark);
    const hubLabel = label("KTM", "#ffd36e"); hubLabel.position.copy(hubV.clone().multiplyScalar(1.1)); world.add(hubLabel);
    const rings: THREE.Mesh[] = [];
    let n = 0;
    for (const s of stations) {
      const ll = AIRPORTS[s.code];
      if (!ll) continue;
      const base = toVec(ll[0], ll[1]);
      const color = LEVEL[s.level] ?? LEVEL.grey;
      const h = 0.05 + 0.26 * (s.invoices / maxInv);
      if (s.code !== "KTM") {
        const pillar = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.013, h, 12),
          new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.92 }));
        pillar.position.copy(base.clone().multiplyScalar(1 + h / 2));
        pillar.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), base.clone().normalize());
        pillar.userData.code = s.code;
        world.add(pillar); pickables.push(pillar);
        const tag = label(s.code, "#" + color.toString(16).padStart(6, "0"));
        tag.position.copy(base.clone().multiplyScalar(1 + h + 0.05)); world.add(tag);
        tag.userData.code = s.code; pickables.push(tag);
      }
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.016, 0.024, 32), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.85, side: THREE.DoubleSide }));
      ring.position.copy(base.clone().multiplyScalar(1.003));
      ring.lookAt(base.clone().multiplyScalar(2));
      world.add(ring); rings.push(ring);
      if (s.code === "KTM") continue;
      const mid = hubV.clone().add(base).multiplyScalar(0.5);
      const lift = 1 + hubV.distanceTo(base) * 0.42;
      const curve = new THREE.QuadraticBezierCurve3(hubV.clone().multiplyScalar(1.01), mid.normalize().multiplyScalar(lift), base.clone().multiplyScalar(1.01));
      const pts = curve.getPoints(80);
      const arcGeo = new THREE.BufferGeometry().setFromPoints(pts);
      const arc = new THREE.Line(arcGeo, new THREE.LineDashedMaterial({ color: 0xffd36e, dashSize: 0.025, gapSize: 0.018, transparent: true, opacity: 0.8 }));
      arc.computeLineDistances();
      world.add(arc);
      const mat = new THREE.SpriteMaterial({ map: planeTex, transparent: true, depthWrite: false });
      const sprite = new THREE.Sprite(mat);
      sprite.scale.set(0.17, 0.17 * 157 / 480, 1);
      world.add(sprite);
      flights.push({ curve, sprite, mat, t: (n++ * 0.37) % 1, dir: 1, speed: 0.0011 + Math.random() * 0.0005, pause: 0 });
    }
    // Kathmandu faces the camera, a little to the right; the globe sways gently either side of it
    let baseY = Math.atan2(-hubV.x, hubV.z) + 0.2;
    world.rotation.y = baseY;
    world.rotation.x = 0.45;

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h, false);
      camera.aspect = w / h; camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize); ro.observe(el);

    let drag: { x: number; y: number; rx: number; ry: number } | null = null, moved = false, sway = !still, swayT = 0;
    const down = (e: PointerEvent) => { drag = { x: e.clientX, y: e.clientY, rx: world.rotation.x, ry: world.rotation.y }; moved = false; el.setPointerCapture(e.pointerId); };
    const move = (e: PointerEvent) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
      world.rotation.y = drag.ry + dx * 0.006;
      world.rotation.x = Math.max(-1.1, Math.min(1.1, drag.rx + dy * 0.004));
      baseY = world.rotation.y - Math.sin(swayT) * 0.3;
    };
    const ray = new THREE.Raycaster(), ptr = new THREE.Vector2();
    const up = (e: PointerEvent) => {
      if (drag && !moved && onPick) {
        const r = el.getBoundingClientRect();
        ptr.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
        ray.setFromCamera(ptr, camera);
        const hit = ray.intersectObjects(pickables)[0];
        if (hit) onPick(hit.object.userData.code);
      }
      drag = null;
    };
    el.addEventListener("pointerdown", down); el.addEventListener("pointermove", move); el.addEventListener("pointerup", up);
    const enter = () => { sway = false; }, leave = () => { sway = !still; };
    el.addEventListener("pointerenter", enter); el.addEventListener("pointerleave", leave);

    const a = new THREE.Vector3(), b = new THREE.Vector3();
    const place = (f: Flight) => {
      const p = f.curve.getPoint(f.t);
      f.sprite.position.copy(p);
      // point the nose along the flight, as seen on screen
      const ahead = f.curve.getPoint(Math.min(1, Math.max(0, f.t + 0.01 * f.dir)));
      a.copy(p).applyMatrix4(world.matrixWorld).project(camera);
      b.copy(ahead).applyMatrix4(world.matrixWorld).project(camera);
      const dx = (b.x - a.x) * el.clientWidth, dy = (b.y - a.y) * el.clientHeight;
      const right = dx > 0;
      f.mat.map = right ? planeTexR : planeTex;
      f.mat.rotation = right ? Math.atan2(dy, dx) : Math.atan2(-dy, -dx);
      // climbing out and descending in: smaller near the airports
      const k = Math.sin(Math.PI * f.t);
      const size = 0.13 + 0.11 * k;
      f.sprite.scale.set(size, size * 157 / 480, 1);
    };

    let raf = 0, t0 = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(50, now - t0); t0 = now;
      if (sway && !drag) { swayT += dt / 5200; world.rotation.y = baseY + Math.sin(swayT) * 0.3; }
      world.updateMatrixWorld();
      if (!still) {
        clouds.rotation.y += 0.00004 * dt;
        for (const f of flights) {
          if (f.pause > 0) { f.pause -= dt; place(f); continue; }
          f.t += f.speed * f.dir * dt / 16;
          if (f.t >= 1 || f.t <= 0) { f.t = Math.min(1, Math.max(0, f.t)); f.dir = f.dir === 1 ? -1 : 1; f.pause = 900; }
          place(f);
        }
        const pulse = 1 + 0.4 * Math.sin(now / 420);
        rings.forEach((r) => r.scale.setScalar(pulse));
        hubMark.scale.setScalar(1 + 0.25 * Math.sin(now / 300));
      } else {
        for (const f of flights) { f.t = 0.5; place(f); }
      }
      renderer.render(scene, camera);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf); ro.disconnect();
      el.removeEventListener("pointerdown", down); el.removeEventListener("pointermove", move); el.removeEventListener("pointerup", up);
      el.removeEventListener("pointerenter", enter); el.removeEventListener("pointerleave", leave);
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose?.();
        const mat = m.material as (THREE.Material & { map?: THREE.Texture | null }) | THREE.Material[] | undefined;
        (Array.isArray(mat) ? mat : mat ? [mat] : []).forEach((x) => { (x as { map?: THREE.Texture | null }).map?.dispose(); x.dispose(); });
      });
      [planeTex, planeTexR, cloudTex].forEach((t) => t.dispose());
      Object.values(earthMat.uniforms).forEach((u) => (u.value as THREE.Texture).dispose?.());
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, [stations, onPick]);
  return <div ref={host} className="db-globe" role="img" aria-label="The Earth with Kathmandu and the stations, each coloured by its invoice status, and our aircraft flying to each. Drag to turn it." />;
}
