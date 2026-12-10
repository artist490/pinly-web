// Сцена 6. Финал: знак опускается, лёгкое тепло, адрес.
import * as THREE from '../../vendor/three.module.js';
import { makeCard, viewSize, setCardOpacity } from '../kit.js';
import { ease, lerp, rngFor } from '../rng.js';

const DRIFT = ['12-dining', '16-cake', '23-canal', '28-cozy-lounge', '35-banks', '11-living2'];

export default {
  id: 'final',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, ctx.camera.position.z, ctx.aspect);
    const rng = rngFor('final');

    const bg = new THREE.Mesh(
      new THREE.PlaneGeometry(ctx.view.w * 1.2, ctx.view.h * 1.2),
      new THREE.MeshBasicMaterial({ map: ctx.warmGradient }),
    );
    bg.position.z = -2;
    group.add(bg);

    // Размытые фотографии уходят вверх — фон остаётся живым.
    const cards = DRIFT.map((name, i) => {
      const w = view.w * (0.34 + rng() * 0.3);
      const card = makeCard(ctx.textures[name], w, { shadowOpacity: 0 });
      card.position.set(
        -view.w * 0.62 + rng() * view.w * 1.24,
        -view.h * 0.7 - i * 0.6,
        -1.6 - rng(),
      );
      card.rotation.z = (rng() - 0.5) * 0.4;
      setCardOpacity(card, 0);
      group.add(card);
      return {
        card,
        baseX: card.position.x,
        baseRot: card.rotation.z,
        drift: (rng() - 0.5) * 0.5,
        baseY: card.position.y,
      };
    });

    return {
      group,
      update(p, local) {
        cards.forEach((c, i) => {
          const t = local + i * 0.35;
          c.card.position.y = c.baseY + ease.soft(Math.min(1, t / 4)) * view.h * 1.9;
          c.card.position.x = c.baseX + c.drift * local * 0.12;
          c.card.rotation.z = c.baseRot + c.drift * local * 0.05;
          setCardOpacity(c.card, 0.16 * Math.min(1, local / 1.2));
        });
      },
    };
  },
};
