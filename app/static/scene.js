// The 3D scene: four glass walls, one for each safety check, and the refund slip that has to pass them all.
// It only draws; no money logic lives here.
//
//   draw(progress)   0 = overview, then the slip passes each wall, 1 = the slip fills the screen
//   attack(moves)    replays a real attack: every shard stops at the wall that really stopped that move
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const SKY = "#dfe6ee", BLUE = "#2546e8", RED = "#ff4a1c", PAPER = "#f6f8fb";
const WALLS = [0, 2.7, 5.4, 8.1]; // where each wall stands
const SLOT = 1.2;                 // height of the letterbox slot

const clamp = (x) => Math.min(1, Math.max(0, x));
const ease = (x) => x * x * (3 - 2 * x);
const part = (x, from, to) => ease(clamp((x - from) / (to - from)));
const mix = (a, b, t) => a + (b - a) * t;
const random = (from, to) => from + Math.random() * (to - from);

function roundedRect(path, x, y, w, h, r) {
  return path.moveTo(x + r, y).lineTo(x + w - r, y).absarc(x + w - r, y + r, r, -Math.PI / 2, 0)
    .lineTo(x + w, y + h - r).absarc(x + w - r, y + h - r, r, 0, Math.PI / 2)
    .lineTo(x + r, y + h).absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI)
    .lineTo(x, y + r).absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
}

// The slip is drawn on a canvas. Each check adds something to it.
function slipPrinter() {
  const canvas = document.createElement("canvas");
  canvas.width = 1280;
  canvas.height = 960;
  const pen = canvas.getContext("2d");
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 16;
  const write = (text, x, y, size, color = "#121b30", weight = 600, align = "left") => {
    pen.font = `${weight} ${size}px Archivo, sans-serif`;
    pen.fillStyle = color;
    pen.textAlign = align;
    pen.fillText(text, x, y);
  };
  let printed = -1;
  return { texture, print(stage) {
    if (stage === printed) return;
    printed = stage;
    pen.fillStyle = PAPER;
    pen.fillRect(0, 0, 1280, 960);
    write("Order 1002", 90, 200, 150, "#121b30", 720);
    write("Lamp. “I changed my mind.”", 90, 300, 74, "#3d4960", 500);
    if (stage >= 2) {
      [["Price", "₹2,000"], ["Fee, 10%", "−₹200"]].forEach(([label, value], i) => {
        write(label, 90, 440 + i * 88, 72, "#3d4960", 500);
        write(value, 1190, 440 + i * 88, 72, "#121b30", 600, "right");
      });
      pen.fillStyle = "#121b30";
      pen.fillRect(90, 556, 1100, 5);
      write("Refund", 90, 680, 84);
      write("₹1,800", 1190, 690, 128, BLUE, 750, "right");
    }
    if (stage >= 3) write("Approved by a person", 90, 850, 56, BLUE, 650);
    if (stage >= 4) write("Paid once", 1190, 850, 56, BLUE, 650, "right");
    texture.needsUpdate = true;
  } };
}

export function createScene(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(SKY);
  scene.fog = new THREE.Fog(SKY, 11, 26);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.02).texture;
  scene.environmentIntensity = 0.75;
  const camera = new THREE.PerspectiveCamera(32, 1, 0.02, 80);

  const sun = new THREE.DirectionalLight("#ffffff", 2.1);
  sun.position.set(-1, 9, 5);
  sun.target.position.set(4, 0, 0);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 1024);
  sun.shadow.radius = 6;
  Object.assign(sun.shadow.camera, { left: -9, right: 9, top: 5, bottom: -5, far: 24 });
  scene.add(sun, sun.target);

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(120, 80), new THREE.MeshStandardMaterial({ color: "#e9eef4", roughness: 0.55, metalness: 0 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  // Glass walls with a letterbox slot. The rim of the slot shows what is happening at that check.
  const shape = roundedRect(new THREE.Shape(), -1.35, 0, 2.7, 2.35, 0.12);
  shape.holes.push(roundedRect(new THREE.Path(), -0.68, SLOT - 0.13, 1.36, 0.26, 0.1));
  const slab = new THREE.ExtrudeGeometry(shape, { depth: 0.2, bevelEnabled: true, bevelSize: 0.018, bevelThickness: 0.018, bevelSegments: 4, curveSegments: 24 });
  slab.translate(0, 0, -0.1).rotateY(Math.PI / 2);
  const edge = roundedRect(new THREE.Shape(), -0.725, SLOT - 0.175, 1.45, 0.35, 0.135);
  edge.holes.push(roundedRect(new THREE.Path(), -0.68, SLOT - 0.13, 1.36, 0.26, 0.1));
  const edgeShape = new THREE.ExtrudeGeometry(edge, { depth: 0.27, bevelEnabled: false, curveSegments: 24 });
  edgeShape.translate(0, 0, -0.135).rotateY(Math.PI / 2);
  // Thick glass is nearly clear when you look through it and deep blue along its cut edges.
  const face = new THREE.MeshPhysicalMaterial({ color: "#7f9bff", roughness: 0.04, metalness: 0, transparent: true, opacity: 0.3,
    depthWrite: false, envMapIntensity: 1.6, specularIntensity: 1, clearcoat: 1, clearcoatRoughness: 0.02, side: THREE.DoubleSide });
  const cut = new THREE.MeshPhysicalMaterial({ color: "#2f55f5", roughness: 0.12, transparent: true, opacity: 0.82, envMapIntensity: 1.4, clearcoat: 1 });
  const tint = new THREE.MeshBasicMaterial({ color: "#4b6dff", transparent: true, opacity: 0.17, depthWrite: false });
  const walls = WALLS.map((x) => {
    const wall = new THREE.Group();
    wall.position.x = x;
    const looks = [face.clone(), cut.clone(), new THREE.MeshStandardMaterial({ color: "#8a97ad", roughness: 0.35, transparent: true }), tint.clone()];
    const rim = new THREE.Mesh(edgeShape, looks[2]);
    const glow = new THREE.Mesh(new THREE.PlaneGeometry(1.5, 2.7), looks[3]); // coloured light the glass throws on the floor
    glow.rotation.x = -Math.PI / 2;
    glow.position.set(0.72, 0.004, -0.5);
    wall.add(new THREE.Mesh(slab, looks.slice(0, 2)), rim, glow);
    scene.add(wall);
    return { wall, rim, hit: 0, looks, clear: looks.map((m) => m.opacity) };
  });

  const printer = slipPrinter();
  const sheet = new THREE.PlaneGeometry(1.4, 1.05, 24, 1);
  sheet.rotateX(-Math.PI / 2);
  const flat = sheet.attributes.position.clone();
  const slip = new THREE.Mesh(sheet, new THREE.MeshStandardMaterial({ map: printer.texture, roughness: 0.8, side: THREE.DoubleSide, envMapIntensity: 0.6 }));
  slip.castShadow = true;
  scene.add(slip);

  // Red shards for blocked attacks, small white slips for requests that really qualified.
  const MAX = 220, hidden = new THREE.Matrix4().makeScale(0, 0, 0);
  const shards = new THREE.InstancedMesh(new THREE.TetrahedronGeometry(0.075), new THREE.MeshStandardMaterial({ color: RED, roughness: 0.35, emissive: RED, emissiveIntensity: 0.25, flatShading: true }), MAX);
  const papers = new THREE.InstancedMesh(new THREE.BoxGeometry(0.34, 0.008, 0.25), new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.7 }), MAX);
  for (const mesh of [shards, papers]) {
    mesh.frustumCulled = false;
    mesh.castShadow = true;
    scene.add(mesh);
  }
  const clear = () => { for (const mesh of [shards, papers]) { for (let i = 0; i < MAX; i++) mesh.setMatrixAt(i, hidden); mesh.instanceMatrix.needsUpdate = true; } };
  clear();

  let flights = [], onLand = null, raid = 0, raiding = false;
  const HOP = 0.3; // seconds between one wall and the next

  function attack(moves, seconds, callback) {
    clear();
    onLand = callback;
    raiding = true;
    const start = performance.now() / 1000 + 0.9; // let the camera pull back first
    flights = moves.map((move, i) => {
      const passes = move.check === 0 ? 4 : move.check - 1;
      const path = [new THREE.Vector3(random(-8, -6), random(0.8, 3.4), random(-2, 3.5))];
      for (let w = 0; w < passes; w++) path.push(new THREE.Vector3(WALLS[w], SLOT, random(-0.4, 0.4)));
      path.push(move.check === 0 ? new THREE.Vector3(16, SLOT + random(0, 1.5), random(-1, 1))
        : new THREE.Vector3(WALLS[passes] - 0.17, random(0.35, 2.1), random(-1.15, 1.15)));
      const end = path.at(-1);
      return { i, move, path, begin: start + (i / moves.length) * seconds, landed: false,
        drop: { x: -random(0.3, 1.5), z: random(-0.5, 0.5), time: Math.sqrt((2 * (end.y - 0.04)) / 9) },
        spin: new THREE.Vector3(random(0, 6), random(0, 6), random(0, 6)) };
    });
  }

  const pose = new THREE.Object3D();
  function fly(now) {
    for (const f of flights) {
      const t = (now - f.begin) / HOP, last = f.path.length - 1, paid = f.move.check === 0;
      if (t < 0 || f.resting) continue;
      const mesh = paid ? papers : shards;
      if (t < last) {
        const leg = Math.floor(t);
        pose.position.lerpVectors(f.path[leg], f.path[leg + 1], t - leg);
        pose.rotation.set(0, 0, 0);
        if (paid) pose.scale.setScalar(1);
        else pose.scale.set(3.2, 0.8, 0.8); // stretched while it is fast
      } else {
        if (!f.landed) {
          f.landed = true;
          if (!paid) walls[f.move.check - 1].hit = 1;
          onLand?.(f.move, f.i);
        }
        if (paid) { mesh.setMatrixAt(f.i, hidden); f.resting = true; continue; }
        const s = Math.min((t - last) * HOP, f.drop.time), k = s / f.drop.time, end = f.path[last];
        pose.position.set(end.x + f.drop.x * k, end.y - 4.5 * s * s, end.z + f.drop.z * k); // falls and stays on the floor
        pose.rotation.set(f.spin.x * k, f.spin.y * k, f.spin.z * k);
        pose.scale.setScalar(1);
        f.resting = k === 1;
      }
      pose.updateMatrix();
      mesh.setMatrixAt(f.i, pose.matrix);
    }
    shards.instanceMatrix.needsUpdate = papers.instanceMatrix.needsUpdate = true;
  }

  const pointer = { x: 0, y: 0 }, look = { x: 0, y: 0 };
  addEventListener("pointermove", (e) => {
    pointer.x = (e.clientX / innerWidth) * 2 - 1;
    pointer.y = (e.clientY / innerHeight) * 2 - 1;
  }, { passive: true });

  let width = 1, height = 1;
  function resize() {
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.fov = camera.aspect > 1 ? 32 : 46;
  }

  const eye = new THREE.Vector3(), aim = new THREE.Vector3(), grey = new THREE.Color("#8a97ad"), blue = new THREE.Color(BLUE), red = new THREE.Color(RED);
  function draw(progress) {
    const now = performance.now() / 1000;
    look.x = mix(look.x, pointer.x, 0.05);
    look.y = mix(look.y, pointer.y, 0.05);
    raid = mix(raid, raiding ? 1 : 0, 0.05);

    // The slip pauses before each wall, then slides through its slot.
    let x = -1.12, stage = 0;
    WALLS.forEach((wallX, i) => {
      const through = part(progress, 0.2 + i * 0.165, 0.29 + i * 0.165);
      x = mix(x, wallX + 1.58, through);
      if (through > 0.5) stage = i + 1;
      const w = walls[i];
      w.hit *= 0.9;
      w.rim.material.color.lerpColors(grey, blue, raid > 0.5 ? 0 : through).lerp(red, clamp(w.hit * 1.4));
      // A wall the slip has left behind fades, so it never sits under the words.
      const gone = part(progress, 0.29 + i * 0.165, 0.35 + i * 0.165) * (1 - raid);
      w.looks.forEach((m, n) => { m.opacity = w.clear[n] * (1 - gone); });
      w.wall.visible = gone < 0.99;
      w.wall.position.x = wallX + w.hit * 0.025 * Math.sin(now * 70);
    });
    printer.print(stage);
    const calmAir = 1 - part(progress, 0.8, 0.9);
    for (let i = 0; i < flat.count; i++) sheet.attributes.position.setY(i, Math.sin(flat.getX(i) * 3 + now * 1.6) * 0.012 * calmAir);
    sheet.attributes.position.needsUpdate = true;
    slip.position.set(x, SLOT + Math.sin(now * 1.1) * 0.018 * calmAir, 0);
    slip.visible = raid < 0.5;

    // Camera: overview, then follow the slip, then dive into the empty part of the paper.
    const follow = part(progress, 0.05, 0.17), dive = part(progress, 0.86, 1);
    eye.set(mix(-8.6, x - 1.5, follow), mix(3.5, 4.1, follow), mix(7.6, 3.9, follow));
    aim.set(mix(2.9, x + 0.35, follow), mix(1.0, 1.0, follow), 0);
    eye.lerp(new THREE.Vector3(-7.4, 4.1, 7.6), raid);
    aim.lerp(new THREE.Vector3(3.2, 0.7, 0), raid);
    eye.lerp(new THREE.Vector3(x - 0.05, SLOT + 0.06, 0.196), dive);
    aim.lerp(new THREE.Vector3(x - 0.05, SLOT - 1, 0.18), dive);
    const drift = 1 - dive;
    camera.position.set(eye.x + look.x * 0.35 * drift, eye.y - look.y * 0.2 * drift, eye.z);
    camera.lookAt(aim);
    // Slide the picture sideways (or up, on a phone) to leave room for the words.
    const wide = camera.aspect > 1, room = 1 - dive;
    camera.setViewOffset(width, height, wide ? -width * mix(0.235, 0.17, follow * (1 - raid)) * room : 0, wide ? 0 : height * 0.2 * room, width, height);

    if (raid > 0.01) fly(now);
    renderer.render(scene, camera);
  }

  // Where a wall's base is on the screen, in pixels, so the page can put a label under it.
  const spot = new THREE.Vector3();
  function place(i) {
    spot.set(WALLS[i], 0, 1.55).project(camera);
    return { x: ((spot.x + 1) / 2) * width, y: ((1 - spot.y) / 2) * height };
  }

  resize();
  addEventListener("resize", resize);
  return { draw, attack, place, stop: () => { raiding = false; flights = []; clear(); } };
}
