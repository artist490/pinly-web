// Сцена 3. Стена идей: мозаика из сохранённых фото медленно едет вверх.
import * as THREE from '../../vendor/three.module.js';
import { makeCard, viewSize } from '../kit.js';
import { rngFor } from '../rng.js';

const PICKS = [
  '29-scandi', '16-cake', '20-machu', '08-sofa', '44-sofa-cats', '45-sofa3', '12-dining',
  '18-curry', '21-mountain-drive', '28-cozy-lounge', '17-laksa', '23-canal', '46-golden-room',
  '37-pici', '25-akaroa', '44-sofa-cats', '19-grilled-cheese', '49-sofa4', '30-living-dog',
  '22-prague', '40-white-kitchen', '24-great-scene', '43-new-sofas', '15-decor', '27-shabby-sofa',
  '39-mgu-kitchen', '13-berlin-kitchen', '33-istanbul', '36-spring', '09-sofa2', '48-homing-sofa',
  '34-village', '35-banks', '06-cottage', '11-living2', '47-new-sofa2', '38-leather-sofa',
];

export default {
  id: 'wall',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, ctx.camera.position.z, ctx.aspect);
    const rng = rngFor('wall');

    const cols = ctx.aspect < 0.85 ? 2 : ctx.aspect < 1.25 ? 3 : 5;
    const gap = view.w * 0.018;
    const cardW = (view.w * 1.04 - gap * (cols - 1)) / cols;

    // Раскладываем фотографии по колонкам.
    const buckets = Array.from({ length: cols }, () => []);
    PICKS.forEach((name, i) => buckets[i % cols].push(name));

    const columns = buckets.map((names) => {
      const cards = [];
      let y = 0;
      for (const name of names) {
        const tex = ctx.textures[name];
        const aspect = tex.image.height / tex.image.width;
        const h = cardW * aspect;
        const card = makeCard(tex, cardW, { shadowOpacity: 0.28 });
        card.position.set(0, 0, -1.2);
        card.userData.baseY = y;
        card.userData.h = h;
        card.userData.rot = (rng() - 0.5) * 0.012;
        group.add(card);
        cards.push(card);
        y += h + gap;
      }
      return { cards, cycle: y };
    });

    // Группа чуть повёрнута — стена получает объём.
    group.rotation.y = -0.09;
    group.rotation.x = 0.02;

    return {
      group,
      update(p, local) {
        const scroll = local * 0.62;
        const span = ctx.view.h * 1.25;
        columns.forEach((col, ci) => {
          const x = -ctx.view.w / 2 + cardW / 2 + ci * (cardW + gap);
          col.cards.forEach((card) => {
            const base = card.userData.baseY;
            const cycle = col.cycle;
            let y = base - scroll;
            y = ((y % cycle) + cycle) % cycle; // ноль-в-ноль
            card.position.y = y - span / 2;
            card.position.x = x;
            card.rotation.z = card.userData.rot;
          });
        });
      },
    };
  },
};
