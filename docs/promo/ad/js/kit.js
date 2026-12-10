// Общие примитивы сцен: карточки с мягкими уголками, тени, фоны, текст на canvas.
import * as THREE from '../vendor/three.module.js';

let maskCache = null;
let shadowCache = null;

// Белая маска со скруглёнными углами: используется как alphaMap карточки.
export function roundedMask(size = 256, radius = 44) {
  if (maskCache) return maskCache;
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d');
  g.fillStyle = '#000';
  g.fillRect(0, 0, size, size);
  g.fillStyle = '#fff';
  const r = radius;
  g.beginPath();
  g.moveTo(r, 0);
  g.lineTo(size - r, 0);
  g.quadraticCurveTo(size, 0, size, r);
  g.lineTo(size, size - r);
  g.quadraticCurveTo(size, size, size - r, size);
  g.lineTo(r, size);
  g.quadraticCurveTo(0, size, 0, size - r);
  g.lineTo(0, r);
  g.quadraticCurveTo(0, 0, r, 0);
  g.closePath();
  g.fill();
  maskCache = new THREE.CanvasTexture(c);
  maskCache.colorSpace = THREE.NoColorSpace;
  return maskCache;
}

// Маска под конкретное соотношение сторон ячейки: углы остаются круглыми.
const maskByRatio = new Map();
export function roundedMaskFor(w, h) {
  const key = `${(w / h).toFixed(2)}`;
  if (maskByRatio.has(key)) return maskByRatio.get(key);
  const size = 256;
  const c = document.createElement('canvas');
  c.width = Math.round(size * Math.max(0.2, w / h));
  c.height = size;
  const g = c.getContext('2d');
  g.fillStyle = '#000';
  g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = '#fff';
  const r = size * 0.09;
  g.beginPath();
  g.moveTo(r, 0);
  g.lineTo(c.width - r, 0);
  g.quadraticCurveTo(c.width, 0, c.width, r);
  g.lineTo(c.width, c.height - r);
  g.quadraticCurveTo(c.width, c.height, c.width - r, c.height);
  g.lineTo(r, c.height);
  g.quadraticCurveTo(0, c.height, 0, c.height - r);
  g.lineTo(0, r);
  g.quadraticCurveTo(0, 0, r, 0);
  g.closePath();
  g.fill();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.NoColorSpace;
  maskByRatio.set(key, tex);
  return tex;
}

// Мягкая тень под карточкой.
export function shadowTexture() {
  if (shadowCache) return shadowCache;
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(128, 128, 30, 128, 128, 126);
  grd.addColorStop(0, 'rgba(40,28,18,0.55)');
  grd.addColorStop(0.55, 'rgba(40,28,18,0.28)');
  grd.addColorStop(1, 'rgba(40,28,18,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 256, 256);
  shadowCache = new THREE.CanvasTexture(c);
  shadowCache.colorSpace = THREE.SRGBColorSpace;
  return shadowCache;
}

// Тёплый мягкий фон: радиальный градиент на холсте.
export function warmBackground(inner = '#fffaf3', outer = '#e8ddcd') {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 256;
  const g = c.getContext('2d');
  const grd = g.createLinearGradient(0, 0, 0, 256);
  grd.addColorStop(0, outer);
  grd.addColorStop(0.55, inner);
  grd.addColorStop(1, outer);
  g.fillStyle = grd;
  g.fillRect(0, 0, 64, 256);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// Карточка-фотография со скруглёнными углами и падающей тенью.
// Возвращает группу: картинка + тень. Высота считается по пропорциям оригинала.
export function makeCard(texture, width, opts = {}) {
  const img = texture.image;
  const aspect = img.height / img.width;
  const height = width * aspect;
  const group = new THREE.Group();

  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(width * 1.12, height * 1.12),
    new THREE.MeshBasicMaterial({
      map: shadowTexture(),
      transparent: true,
      opacity: opts.shadowOpacity ?? 0.5,
      depthWrite: false,
    }),
  );
  shadow.position.set(0.02, -0.035, -0.03);
  shadow.userData.baseOpacity = opts.shadowOpacity ?? 0.5;
  group.add(shadow);

  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.MeshBasicMaterial({
      map: texture,
      alphaMap: roundedMask(),
      transparent: true,
      opacity: opts.opacity ?? 1,
    }),
  );
  group.add(mesh);
  group.userData.height = height;
  group.userData.mesh = mesh;
  return group;
}

// Карточка, вписанная в ячейку: фотография обрезается по центру, без искажений.
export function makeCoverCard(texture, w, h, opts = {}) {
  const img = texture.image;
  const imgAspect = img.width / img.height;
  const cellAspect = w / h;
  const map = texture.clone();
  map.needsUpdate = true;
  if (imgAspect > cellAspect) {
    const rx = cellAspect / imgAspect;
    map.repeat.set(rx, 1);
    map.offset.set((1 - rx) / 2, 0);
  } else {
    const ry = imgAspect / cellAspect;
    map.repeat.set(1, ry);
    map.offset.set(0, (1 - ry) / 2);
  }

  const group = new THREE.Group();
  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(w * 1.08, h * 1.08),
    new THREE.MeshBasicMaterial({
      map: shadowTexture(),
      transparent: true,
      opacity: opts.shadowOpacity ?? 0.4,
      depthWrite: false,
    }),
  );
  shadow.position.set(0.02, -0.03, -0.02);
  shadow.userData.baseOpacity = opts.shadowOpacity ?? 0.4;
  group.add(shadow);

  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(w, h),
    new THREE.MeshBasicMaterial({
      map,
      alphaMap: roundedMaskFor(w, h),
      transparent: true,
      opacity: opts.opacity ?? 1,
    }),
  );
  group.add(mesh);
  group.userData.height = h;
  group.userData.mesh = mesh;
  return group;
}

// Прозрачность карточки целиком: снимок и его тень гаснут вместе.
export function setCardOpacity(card, value) {
  const mesh = card.userData.mesh;
  if (mesh) mesh.material.opacity = value;
  const shadow = card.children[0];
  if (shadow && shadow.material) {
    shadow.material.opacity = (shadow.userData.baseOpacity ?? 0.4) * value;
  }
}

// Текстовая плашка на canvas (чат-бабл, подпись доски).
export function bubbleTexture(text, opts = {}) {
  const w = opts.width ?? 1024;
  const h = opts.height ?? 512;
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const g = c.getContext('2d');
  g.clearRect(0, 0, w, h);

  const pad = opts.pad ?? 56;
  const radius = opts.radius ?? 72;
  const bubbleW = opts.bubbleWidth ?? w - pad * 2;
  const bubbleH = opts.bubbleHeight ?? h - pad * 2;

  // Тень
  g.save();
  g.shadowColor = 'rgba(48,34,22,0.22)';
  g.shadowBlur = 34;
  g.shadowOffsetY = 14;
  g.fillStyle = opts.fill ?? '#fffdf9';
  roundRect(g, pad, pad, bubbleW, bubbleH, radius);
  g.fill();
  g.restore();

  if (opts.accent) {
    g.fillStyle = opts.accent;
    roundRect(g, pad, pad, 18, bubbleH, 9);
    g.fill();
  }

  g.fillStyle = opts.color ?? '#221a12';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.font = `${opts.weight ?? 600} ${opts.fontSize ?? 74}px Geist, "Segoe UI", sans-serif`;
  const lines = String(text).split('\n');
  const lh = (opts.lineHeight ?? 96);
  const startY = h / 2 - ((lines.length - 1) * lh) / 2;
  lines.forEach((line, i) => g.fillText(line, w / 2, startY + i * lh, bubbleW - pad));

  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.lineTo(x + w - r, y);
  g.quadraticCurveTo(x + w, y, x + w, y + r);
  g.lineTo(x + w, y + h - r);
  g.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  g.lineTo(x + r, y + h);
  g.quadraticCurveTo(x, y + h, x, y + h - r);
  g.lineTo(x, y + r);
  g.quadraticCurveTo(x, y, x + r, y);
  g.closePath();
}

// Видимая область камеры в мировых единицах на расстоянии dist.
export function viewSize(camera, dist, aspect) {
  const h = 2 * Math.tan((camera.fov * Math.PI) / 360) * dist;
  return { w: h * aspect, h };
}

// Плоскость, закрывающая кадр по высоте/ширине с сохранением пропорций.
export function coverScale(texture, viewW, viewH) {
  const img = texture.image;
  const imgAspect = img.width / img.height;
  const viewAspect = viewW / viewH;
  if (imgAspect > viewAspect) {
    // ширина ограничена — считаем по высоте
    const h = viewH;
    return { w: h * imgAspect, h };
  }
  const w = viewW;
  return { w, h: w / imgAspect };
}
