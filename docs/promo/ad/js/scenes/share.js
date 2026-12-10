// Сцена 5. Показать, а не объяснять: карточка уходит в переписку.
import * as THREE from '../../vendor/three.module.js';
import { makeCard, viewSize, bubbleTexture } from '../kit.js';
import { ease, lerp } from '../rng.js';

// Гасит карточку целиком: и снимок, и его тень.
function fadeCard(card, value) {
  card.userData.mesh.material.opacity = value;
  const shadow = card.children[0];
  if (shadow && shadow.material) shadow.material.opacity = (shadow.userData.baseOpacity ?? 0.5) * value;
}

export default {
  id: 'share',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, 6, ctx.aspect);

    const bg = new THREE.Mesh(
      new THREE.PlaneGeometry(ctx.view.w * 1.2, ctx.view.h * 1.2),
      new THREE.MeshBasicMaterial({ map: ctx.warmGradient }),
    );
    bg.position.z = -1.2;
    group.add(bg);

    const cardW = Math.min(view.w * 0.3, view.h * 0.46);
    const card = makeCard(ctx.textures['03-pasta'], cardW);
    card.children[0].userData.baseOpacity = 0.5;
    card.position.set(-view.w * 0.26, view.h * 0.04, 0);
    group.add(card);

    // Реплика друга: белая плашка с ответом.
    const bubbleW = Math.min(view.w * 0.34, 3.1);
    const bubble = new THREE.Mesh(
      new THREE.PlaneGeometry(bubbleW, bubbleW * 0.4),
      new THREE.MeshBasicMaterial({
        map: bubbleTexture('Да! Такой и хочу', {
          width: 1024,
          height: 560,
          bubbleWidth: 968,
          bubbleHeight: 520,
          fontSize: 96,
          weight: 600,
          color: '#2a2018',
          fill: '#fffdf9',
        }),
        transparent: true,
        opacity: 0,
      }),
    );
    bubble.position.set(view.w * 0.22, view.h * 0.12, 0.4);
    group.add(bubble);

    // Мятный кружок — «друг» рядом с репликой.
    const avatar = new THREE.Mesh(
      new THREE.CircleGeometry(bubbleW * 0.11, 48),
      new THREE.MeshBasicMaterial({ color: 0x2fbf9b, transparent: true, opacity: 0 }),
    );
    avatar.position.set(view.w * 0.22 - bubbleW * 0.64, view.h * 0.12, 0.45);
    group.add(avatar);

    return {
      group,
      update(p, local) {
        // 0–1.4 с: карточку «берут в руку». 1.5–2.7 с: она уходит в чат.
        const lift = ease.soft(Math.min(1, local / 1.4));
        const send = ease.inOut(Math.min(1, Math.max(0, (local - 1.5) / 0.9)));
        const reply = ease.out(Math.min(1, Math.max(0, (local - 2.25) / 0.7)));

        const startX = -view.w * 0.26;
        const endX = view.w * 0.22 - bubbleW * 0.64;
        card.position.x = lerp(startX, endX, send);
        card.position.y = lerp(view.h * 0.04, view.h * 0.12, send);
        card.position.z = lerp(0, 0.2, send);
        card.rotation.z = lerp(0, -0.06, lift) + send * 0.22;
        card.rotation.y = lerp(0, 0.3, send);
        card.scale.setScalar(lerp(1, 0.18, send));
        fadeCard(card, Math.min(1, (1 - Math.max(0, (send - 0.55) / 0.45)) * 1.6));

        bubble.material.opacity = reply;
        bubble.position.y = view.h * 0.12 + (1 - reply) * 0.22;
        bubble.scale.setScalar(lerp(0.92, 1, reply));
        avatar.material.opacity = reply;
        avatar.scale.setScalar(lerp(0.6, 1, reply));
      },
    };
  },
};
