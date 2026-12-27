import * as THREE from "three";
import { prefersReducedMotion, runWhileVisible } from "@/lib/motion";
import { DEMO_LINES } from "@/lib/demo-store";

/* A till roll unrolls across the floor. Each order line it prints stands up as a bar whose height
   is the line's amount; the cancelled line stays flat, because it never counts as a sale. */

const WIDTH = 3;
const LENGTH = 9.4;
const ROWS_START = 2.6; // distance from the torn end to the last order line
const ROW_GAP = 1.12;
const SEGMENTS = 160;
const PX = 190; // texture pixels per world unit
const UNROLL_SECONDS = 2.6;

const rowAt = (i: number) => ROWS_START + (DEMO_LINES.length - 1 - i) * ROW_GAP;

function drawPaper(fonts: { mono: string; display: string }): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = WIDTH * PX;
  canvas.height = LENGTH * PX;
  const c = canvas.getContext("2d")!;
  const y = (fromTail: number) => canvas.height - fromTail * PX;
  const [left, right] = [34, canvas.width - 34];
  c.fillStyle = "#ffffff";
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.fillStyle = c.strokeStyle = "#121316";
  const text = (s: string, x: number, at: number, font: string, align: CanvasTextAlign = "left") => {
    c.font = font;
    c.textAlign = align;
    c.fillText(s, x, at);
  };
  const dash = (at: number) => {
    c.setLineDash([12, 10]);
    c.lineWidth = 3;
    c.beginPath();
    c.moveTo(left, at);
    c.lineTo(right, at);
    c.stroke();
    c.setLineDash([]);
  };

  DEMO_LINES.forEach((line, i) => {
    const at = y(rowAt(i));
    text(line.item, left, at - 4, `600 30px ${fonts.mono}`);
    text(line.amount, left, at + 36, `500 30px ${fonts.mono}`);
    if (line.canceled) {
      c.lineWidth = 5;
      c.beginPath();
      c.moveTo(left - 6, at - 14);
      c.lineTo(left + 292, at - 14);
      c.stroke();
    }
  });
  dash(y(1.98));
  text("NET", left, y(1.42), `700 44px ${fonts.mono}`);
  text("2,990.00", right, y(0.92), `900 112px ${fonts.display}`, "right");
  dash(y(0.62));
  return canvas;
}

/** The sheet is flat on the floor, with the torn end lifting towards the viewer. */
function paperGeometry(): THREE.BufferGeometry {
  const geometry = new THREE.PlaneGeometry(WIDTH, LENGTH, 24, SEGMENTS);
  const position = geometry.attributes.position;
  for (let i = 0; i < position.count; i++) {
    const x = position.getX(i);
    const fromTail = position.getY(i) + LENGTH / 2;
    const curl = Math.max(0, 0.9 - fromTail);
    const tooth = fromTail < 0.001 ? (Math.round((x + WIDTH / 2) / (WIDTH / 24)) % 2) * 0.09 : 0;
    position.setXYZ(i, x, curl * curl * 0.42 + 0.012, -fromTail - tooth);
  }
  // PlaneGeometry runs far edge first; reverse so drawing a prefix reveals from the torn end.
  const index = Array.from(geometry.index!.array);
  const quad = 24 * 6;
  const reversed: number[] = [];
  for (let row = SEGMENTS - 1; row >= 0; row--) reversed.push(...index.slice(row * quad, (row + 1) * quad));
  geometry.setIndex(reversed);
  geometry.computeVertexNormals();
  return geometry;
}

const ease = (t: number) => 1 - (1 - Math.min(1, Math.max(0, t))) ** 3;

export async function mountTillRoll(canvas: HTMLCanvasElement): Promise<() => void> {
  const style = getComputedStyle(document.documentElement);
  const fonts = {
    mono: style.getPropertyValue("--font-rh-mono") || "monospace",
    display: style.getPropertyValue("--font-rh-display") || "sans-serif",
  };
  await Promise.all([
    document.fonts.load(`600 34px ${fonts.mono}`),
    document.fonts.load(`900 128px ${fonts.display}`),
  ]).catch(() => {});

  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 60);
  scene.add(new THREE.HemisphereLight("#ffffff", "#ff9a5c", 1.9));
  const sun = new THREE.DirectionalLight("#fff4e0", 2.6);
  sun.position.set(-5, 9, 3);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.radius = 5;
  sun.shadow.bias = -0.0006;
  Object.assign(sun.shadow.camera, { left: -8, right: 8, top: 8, bottom: -8, far: 30 });
  scene.add(sun);

  const stage = new THREE.Group();
  stage.rotation.y = -0.5;
  scene.add(stage);

  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(40, 40),
    new THREE.ShadowMaterial({ color: "#5a1200", opacity: 0.34 })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  stage.add(floor);

  const texture = new THREE.CanvasTexture(drawPaper(fonts));
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  const sheet = new THREE.Mesh(
    paperGeometry(),
    new THREE.MeshStandardMaterial({ map: texture, roughness: 0.82, side: THREE.DoubleSide })
  );
  sheet.position.z = LENGTH / 2;
  sheet.castShadow = sheet.receiveShadow = true;
  stage.add(sheet);

  const paper = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.85 });
  const rings = document.createElement("canvas");
  rings.width = rings.height = 512;
  const r = rings.getContext("2d")!;
  r.fillStyle = "#f4f4f4";
  r.fillRect(0, 0, 512, 512);
  r.strokeStyle = "rgba(18,19,22,.13)";
  for (let i = 60; i < 256; i += 5) {
    r.beginPath();
    r.arc(256, 256, i, 0, Math.PI * 2);
    r.stroke();
  }
  const ringTexture = new THREE.CanvasTexture(rings);
  ringTexture.colorSpace = THREE.SRGBColorSpace;
  const side = new THREE.MeshStandardMaterial({ map: ringTexture, roughness: 0.9 });
  const roll = new THREE.Group();
  const body = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, WIDTH, 72), [paper, side, side]);
  const core = new THREE.Mesh(
    new THREE.CylinderGeometry(0.3, 0.3, WIDTH + 0.06, 40),
    new THREE.MeshStandardMaterial({ color: "#121316", roughness: 0.6 })
  );
  body.rotation.z = core.rotation.z = Math.PI / 2;
  body.castShadow = body.receiveShadow = true;
  roll.add(body, core);
  stage.add(roll);

  const barX = WIDTH / 2 - 0.48;
  const bars = DEMO_LINES.map((line, i) => {
    const height = line.canceled ? 0.03 : line.minor / 100 / 620;
    const material = new THREE.MeshStandardMaterial({
      color: line.canceled ? "#c3c8cf" : i === 1 ? "#e0330f" : "#1c1e22",
      roughness: 0.42,
    });
    const bar = new THREE.Mesh(new THREE.BoxGeometry(0.66, 1, 0.6), material);
    bar.position.set(barX, 0, LENGTH / 2 - rowAt(i));
    bar.castShadow = bar.receiveShadow = true;
    stage.add(bar);
    return { bar, height, fromTail: rowAt(i) };
  });

  /** Everything follows from how much paper is out. */
  const pose = (out: number, seconds: number) => {
    const rows = Math.round((out / LENGTH) * SEGMENTS);
    sheet.geometry.setDrawRange(0, rows * 24 * 6);
    const radius = 1.28 - (out / LENGTH) * 0.3;
    roll.scale.set(1, radius, radius);
    roll.position.set(0, radius, LENGTH / 2 - out);
    roll.rotation.x = -out / radius;
    bars.forEach(({ bar, height, fromTail }, i) => {
      const grown = ease((out - fromTail - radius * 0.7) / 1.5);
      const breathe = height > 0.1 ? 1 + Math.sin(seconds * 1.1 + i * 1.3) * 0.018 : 1;
      bar.visible = grown > 0;
      bar.scale.y = Math.max(0.001, height * grown * breathe);
      bar.position.y = bar.scale.y / 2 + 0.015;
    });
  };

  const pointer = { x: 0, y: 0 };
  const look = { x: 0, y: 0 };
  const aim = () => {
    camera.position.set(-1.4 + look.x * 1.1, 7.4 - look.y * 0.7, 13.2);
    camera.lookAt(0.1, 0.5, 0.1);
  };
  const resize = () => {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Keep the whole roll in frame when the canvas is narrow.
    camera.fov = w / h < 1.15 ? Math.min(52, 30 * (1.15 / (w / h))) : 30;
    camera.updateProjectionMatrix();
  };

  const still = prefersReducedMotion();
  const render = () => {
    aim();
    renderer.render(scene, camera);
  };
  const observer = new ResizeObserver(() => {
    resize();
    if (still) render();
  });
  resize();
  observer.observe(canvas);

  let stop = () => {};
  const onMove = (e: PointerEvent) => {
    pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
    pointer.y = (e.clientY / window.innerHeight) * 2 - 1;
  };
  if (still) {
    pose(LENGTH - 0.3, 0);
    render();
  } else {
    let began: number | null = null;
    window.addEventListener("pointermove", onMove, { passive: true });
    stop = runWhileVisible(canvas, (seconds) => {
      began ??= seconds;
      const opening = ease((seconds - began) / UNROLL_SECONDS);
      const scrolled = Math.min(1, window.scrollY / window.innerHeight);
      pose(1.6 + (LENGTH - 1.9) * opening * (1 - scrolled * 0.55), seconds);
      look.x += (pointer.x - look.x) * 0.04;
      look.y += (pointer.y - look.y) * 0.04;
      render();
    });
  }

  return () => {
    stop();
    window.removeEventListener("pointermove", onMove);
    observer.disconnect();
    scene.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return;
      o.geometry.dispose();
      for (const m of [o.material].flat() as THREE.Material[]) m.dispose();
    });
    texture.dispose();
    ringTexture.dispose();
    renderer.dispose();
  };
}
