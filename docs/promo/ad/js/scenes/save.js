// Сцена 2. Сохранение: снимки прилетают и садятся на место.
import * as THREE from '../../vendor/three.module.js';
import { makeCard, viewSize, setCardOpacity } from '../kit.js';
import { ease, lerp, rngFor } from '../rng.js';

const PICKS = ['02-living', '03-pasta', '26-bay', '05-mountain', '06-cottage', '07-pancakes'];

export default {
  id: 'save',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, 6, ctx.aspect); // карточки стоят ближе к камере
    const rng = rngFor('save');

    // Тёплый фон.
    const bg = new THREE.Mesh(
      new THREE.PlaneGeometry(ctx.view.w * 1.2, ctx.view.h * 1.2),
      new THREE.MeshBasicMaterial({ map: ctx.warmGradient }),
    );
    bg.position.z = -1;
    group.add(bg);

    const narrow = ctx.aspect < 0.85;
    const cols = narrow ? 2 : 3;
    const rows = Math.ceil(PICKS.length / cols);
    const gapX = view.w * (narrow ? 0.06 : 0.035);
    const gapY = view.h * (narrow ? 0.02 : 0.04);
    const maxBlockH = view.h * (narrow ? 0.68 : 0.62);
    const aspectOf = (name) => ctx.textures[name].image.height / ctx.textures[name].image.width;

    // Раскладка по строкам: в каждой строке своя высота, карточки стоят в ряд.
    const layout = (w) => {
      const rowTops = [];
      let y = 0;
      for (let row = 0; row < rows; row++) {
        const hs = PICKS.slice(row * cols, row * cols + cols).map((n) => aspectOf(n) * w);
        const h = hs.length ? Math.max(...hs) : 0;
        rowTops.push({ top: y, height: h });
        y += h + gapY;
      }
      return { rowTops, blockH: y - gapY };
    };

    let cardW = (view.w * (narrow ? 0.92 : 0.84) - gapX * (cols - 1)) / cols;
    for (let i = 0; i < 6; i++) {
      const { blockH } = layout(cardW);
      if (blockH <= maxBlockH) break;
      cardW *= maxBlockH / blockH;
    }
    const { rowTops } = layout(cardW);
    const totalW = cols * cardW + gapX * (cols - 1);
    // Верхний край блока — чуть ниже верхней кромки кадра.
    const blockTop = view.h * (narrow ? 0.5 : 0.46);

    const cards = PICKS.map((name, i) => {
      const card = makeCard(ctx.textures[name], cardW);
      const col = i % cols;
      const row = Math.floor(i / cols);
      const x = -totalW / 2 + cardW / 2 + col * (cardW + gapX);
      const y = blockTop - rowTops[row].top - card.userData.height / 2;
      const from = {
        x: x + (rng() - 0.5) * view.w * 1.3,
        y: y - view.h * (0.55 + rng() * 0.7),
        z: -1.2 - rng() * 1.8,
        rot: (rng() - 0.5) * 0.8,
        scale: 0.78 + rng() * 0.12,
      };
      card.position.set(from.x, from.y, from.z);
      card.rotation.z = from.rot;
      card.scale.setScalar(from.scale);
      group.add(card);
      return { card, from, to: { x, y, z: 0 }, rot: (rng() - 0.5) * 0.08 };
    });

    return {
      group,
      update(p, local) {
        cards.forEach((c, i) => {
          // Каждая карточка прилетает со своим шагом.
          const delay = i * 0.11;
          const t = Math.min(1, Math.max(0, (local - delay) / 0.95));
          const e = ease.out(t);
          c.card.position.x = lerp(c.from.x, c.to.x, e);
          c.card.position.y = lerp(c.from.y, c.to.y, e);
          c.card.position.z = lerp(c.from.z, c.to.z, e);
          c.card.rotation.z = lerp(c.from.rot, c.rot, e);
          const s = lerp(c.from.scale, 1, e);
          c.card.scale.setScalar(s);
          setCardOpacity(c.card, Math.min(1, e * 1.6));
        });
      },
    };
  },
};
