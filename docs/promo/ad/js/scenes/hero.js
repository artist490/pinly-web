// Сцена 1. Тёплая кухня: идея появляется в кадре.
import * as THREE from '../../vendor/three.module.js';
import { makeCard, coverScale, viewSize } from '../kit.js';
import { ease, lerp, smoothstep } from '../rng.js';

export default {
  id: 'hero',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, ctx.camera.position.z, ctx.aspect);

    const tex = ctx.textures['01-kitchen'];
    const cover = coverScale(tex, view.w, view.h);
    const bg = new THREE.Mesh(
      new THREE.PlaneGeometry(cover.w, cover.h),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true }),
    );
    bg.position.z = 0;
    group.add(bg);

    // Тёплый свет: мягкая световая плёнка поверх кадра.
    const light = new THREE.Mesh(
      new THREE.PlaneGeometry(view.w * 1.2, view.h * 1.2),
      new THREE.MeshBasicMaterial({
        map: ctx.warmGradient,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      }),
    );
    light.position.z = 0.4;
    group.add(light);

    return {
      group,
      update(p, local) {
        // Плавный наезд и лёгкий сдвиг — кадр «дышит».
        const zoom = lerp(1.0, 1.11, ease.soft(Math.min(1, local / 4.2)));
        bg.scale.set(zoom, zoom, 1);
        bg.position.x = lerp(0, -0.12, ease.soft(Math.min(1, local / 4.2)));
        light.material.opacity = 0.24 * ease.soft(Math.min(1, local / 2.4));
        // Кроссфейд в тёплый фон следующей сцены.
        bg.material.opacity = 1 - smoothstep(3.6, 4.2, local);
        light.material.opacity *= bg.material.opacity;
      },
    };
  },
};
