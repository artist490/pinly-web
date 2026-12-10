// Точка входа: собирает сцены, тексты и умеет отрисовать любой момент ролика.
// Никаких requestAnimationFrame: кадр задаётся временем (window.renderAt(t)).
import * as THREE from '../vendor/three.module.js';
import { SHOTS, FORMATS } from './timeline.js';
import { warmBackground } from './kit.js';
import { ease, smoothstep } from './rng.js';

import hero from './scenes/hero.js';
import save from './scenes/save.js';
import wall from './scenes/wall.js';
import board from './scenes/board.js';
import share from './scenes/share.js';
import final from './scenes/final.js';

const SCENES = { hero, save, wall, board, share, final };

const params = new URLSearchParams(location.search);
const fmtName = params.get('format') || 'master';
const FORMAT = FORMATS[fmtName] || FORMATS.master;
const SCALE = FORMAT.duration / FORMATS.master.duration;

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(FORMAT.w, FORMAT.h, false);
renderer.outputColorSpace = THREE.SRGBColorSpace;
document.getElementById('gl').replaceWith(renderer.domElement);
renderer.domElement.id = 'gl';

const camera = new THREE.PerspectiveCamera(40, FORMAT.w / FORMAT.h, 0.1, 100);
camera.position.set(0, 0, 8);

const scene = new THREE.Scene();
scene.background = new THREE.Color('#efe7da');

const ctx = {
  THREE,
  scene,
  camera,
  aspect: FORMAT.w / FORMAT.h,
  view: { w: 1, h: 1 },
  textures: {},
  warmGradient: warmBackground(),
  fmt: fmtName,
};

document.body.dataset.format = fmtName;

// Видимая область на расстоянии камеры.
{
  const h = 2 * Math.tan((camera.fov * Math.PI) / 360) * camera.position.z;
  ctx.view = { w: h * ctx.aspect, h };
}

// --- Подписи и финальный блок -------------------------------------------
const overlay = document.getElementById('overlay');
const captionNodes = [];
SHOTS.forEach((shot) => {
  (shot.captions || []).forEach((cap) => {
    const node = document.createElement('div');
    node.className = `cap ${cap.cls || ''}`;
    node.innerHTML = cap.text.split('\n').map((line) => `<span>${line}</span>`).join('');
    overlay.appendChild(node);
    captionNodes.push({ node, shot, cap });
  });
});

const finale = {
  logo: document.getElementById('logo'),
  word: document.getElementById('wordmark'),
  slogan: document.getElementById('slogan'),
  cta: document.getElementById('cta'),
  credits: document.getElementById('credits'),
};

// --- Текстуры -------------------------------------------------------------
const IMAGE_NAMES = [
  '01-kitchen', '02-living', '03-pasta', '04-coast', '05-mountain', '06-cottage', '07-pancakes',
  '08-sofa', '09-sofa2', '10-modern-room', '11-living2', '12-dining', '13-berlin-kitchen',
  '14-kitchen2', '15-decor', '16-cake', '17-laksa', '18-curry', '19-grilled-cheese', '20-machu',
  '21-mountain-drive', '22-prague', '23-canal', '24-great-scene', '25-akaroa', '26-bay',
  '27-shabby-sofa', '28-cozy-lounge', '29-scandi', '30-living-dog', '31-bedroom', '32-cottage2',
  '33-istanbul', '34-village', '35-banks', '36-spring', '37-pici', '38-leather-sofa',
  '39-mgu-kitchen', '40-white-kitchen', '41-bread-grill', '42-bread2', '43-new-sofas',
  '44-sofa-cats', '45-sofa3', '46-golden-room', '47-new-sofa2', '48-homing-sofa', '49-sofa4',
  '50-sofa5', '52-cupcakes', '53-cookies',
];

const loader = new THREE.TextureLoader();
loader.setPath('assets/img/');

function loadTextures() {
  return Promise.all(
    IMAGE_NAMES.map(
      (name) =>
        new Promise((resolve) => {
          loader.load(
            `${name}.jpg`,
            (tex) => {
              tex.colorSpace = THREE.SRGBColorSpace;
              tex.anisotropy = 8;
              ctx.textures[name] = tex;
              resolve();
            },
            undefined,
            () => resolve(),
          );
        }),
    ),
  );
}

// --- Сборка сцен ----------------------------------------------------------
const built = new Map();
function getShot(id) {
  if (!built.has(id)) {
    const sceneDef = SCENES[id];
    const instance = sceneDef.build(ctx);
    built.set(id, instance);
  }
  return built.get(id);
}

let currentId = null;
function showShot(id) {
  if (currentId === id) return;
  const next = getShot(id);
  if (currentId) {
    const prev = built.get(currentId);
    scene.remove(prev.group);
  }
  scene.add(next.group);
  currentId = id;
}

// --- Отрисовка момента ----------------------------------------------------
const FADE = 0.45;

function renderAt(t) {
  const time = Math.max(0, Math.min(FORMAT.duration, t));

  // Где мы находимся по таймлайну.
  let acc = 0;
  let shot = SHOTS[0];
  let local = 0;
  for (const s of SHOTS) {
    const dur = s.dur * SCALE;
    if (time < acc + dur || s === SHOTS[SHOTS.length - 1]) {
      shot = s;
      local = (time - acc) / SCALE; // локальное время сцены в «мастер»-секундах
      break;
    }
    acc += dur;
  }

  showShot(shot.id);
  document.body.dataset.shot = shot.id;
  const instance = getShot(shot.id);
  instance.update((time - acc) / (shot.dur * SCALE), local);

  // Подписи.
  captionNodes.forEach(({ node, shot: capShot, cap }) => {
    let opacity = 0;
    let dy = 18;
    if (capShot.id === shot.id) {
      const inT = smoothstep(cap.t, cap.t + FADE, local);
      const outT = 1 - smoothstep(cap.out - FADE, cap.out, local);
      opacity = Math.min(inT, outT);
      dy = (1 - inT) * 18;
    }
    node.style.opacity = opacity.toFixed(3);
    node.style.transform = `translate(-50%, ${dy.toFixed(2)}px)`;
  });

  // Финальный блок.
  if (shot.id === 'final') {
    const f = shot.finale;
    const logoT = ease.out(Math.min(1, Math.max(0, (local - f.logo) / 0.9)));
    const wordT = smoothstep(f.word, f.word + 0.5, local);
    const sloganT = smoothstep(f.slogan, f.slogan + 0.5, local);
    const ctaT = smoothstep(f.cta, f.cta + 0.5, local);
    finale.logo.style.opacity = logoT.toFixed(3);
    finale.logo.style.transform = `translate(-50%, ${((1 - logoT) * -70).toFixed(2)}px) scale(${(0.86 + logoT * 0.14).toFixed(3)})`;
    finale.word.style.opacity = wordT.toFixed(3);
    finale.word.style.transform = `translate(-50%, ${((1 - wordT) * 16).toFixed(2)}px)`;
    finale.slogan.style.opacity = sloganT.toFixed(3);
    finale.cta.style.opacity = ctaT.toFixed(3);
    finale.credits.style.opacity = ctaT.toFixed(3);
  } else {
    [finale.logo, finale.word, finale.slogan, finale.cta, finale.credits].forEach((n) => {
      n.style.opacity = '0';
    });
  }

  renderer.render(scene, camera);
}

window.renderAt = renderAt;
window.DURATION = FORMAT.duration;
window.FORMAT = fmtName;

async function boot() {
  await loadTextures();
  if (document.fonts && document.fonts.ready) await document.fonts.ready;
  renderAt(0);
  window.__ready = true;
}

boot();
