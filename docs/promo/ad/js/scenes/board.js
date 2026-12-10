// Сцена 4. Доска: идеи собираются в коллаж, затем доска меняется.
import * as THREE from '../../vendor/three.module.js';
import { makeCoverCard, viewSize, setCardOpacity } from '../kit.js';
import { ease, lerp, rngFor } from '../rng.js';

const BOARD_A = ['46-golden-room', '29-scandi', '08-sofa', '44-sofa-cats'];
const BOARD_B = ['05-mountain', '21-mountain-drive', '24-great-scene', '25-akaroa'];

const SWAP_AT = 3.3; // момент, когда первая доска уходит и приходит вторая

export default {
  id: 'board',

  build(ctx) {
    const group = new THREE.Group();
    const view = viewSize(ctx.camera, 6, ctx.aspect);
    const rng = rngFor('board');

    // Размеры коллажа: ровная сетка 2×2, фото вписываются в ячейку с обрезкой.
    const gap = Math.min(view.w * 0.05, view.h * 0.04);
    const cw = Math.min((view.w * 0.72 - gap) / 2, (view.h * 0.66 - gap) / 2 / 0.82);
    const ch = cw * 0.82;
    const collageW = cw * 2 + gap;
    const collageH = ch * 2 + gap;

    // Подложка доски: тёплая бумага с мягкой тенью.
    const padX = gap * 0.9;
    const padY = gap * 0.7;
    const boardW = collageW + padX * 2;
    const boardH = collageH + padY * 2;
    const boardY = view.h * 0.06;

    const board = new THREE.Mesh(
      new THREE.PlaneGeometry(boardW, boardH),
      new THREE.MeshBasicMaterial({ color: 0xfffaf2 }),
    );
    board.position.set(0, boardY, -0.5);
    group.add(board);

    const shadow = new THREE.Mesh(
      new THREE.PlaneGeometry(boardW * 1.05, boardH * 1.05),
      new THREE.MeshBasicMaterial({ color: 0x2a1d12, transparent: true, opacity: 0.1 }),
    );
    shadow.position.set(0.05, boardY - 0.06, -0.6);
    group.add(shadow);

    // Слоты: две строки по две карточки.
    const slots = [0, 1, 2, 3].map((i) => {
      const row = Math.floor(i / 2);
      const col = i % 2;
      const top = boardY + collageH / 2;
      const rowTop = row === 0 ? top : top - ch - gap;
      return {
        x: -collageW / 2 + cw / 2 + col * (cw + gap),
        y: rowTop - ch / 2,
      };
    });

    const makeSet = (names, setIndex) =>
      names.map((name, i) => {
        const card = makeCoverCard(ctx.textures[name], cw, ch, { shadowOpacity: 0.3 });
        const slot = slots[i];
        const from = {
          x: slot.x + (rng() - 0.5) * view.w * 1.1,
          y: slot.y + view.h * (0.55 + rng() * 0.45),
          z: -2 - rng() * 1.4,
          rot: (rng() - 0.5) * 0.7,
          scale: 0.62,
        };
        card.position.set(from.x, from.y, from.z);
        card.rotation.z = from.rot;
        card.scale.setScalar(from.scale);
        setCardOpacity(card, 0);
        group.add(card);
        return { card, from, slot, index: i, setIndex };
      });

    const setA = makeSet(BOARD_A, 0);
    const setB = makeSet(BOARD_B, 1);

    return {
      group,
      update(p, local) {
        board.scale.setScalar(lerp(0.95, 1, ease.soft(Math.min(1, local / 0.7))));

        // Первая доска: прилёт 0.25 + i*0.15, уход с 3.3 с.
        setA.forEach((c) => {
          const inT = ease.out(clamp01((local - (0.25 + c.index * 0.15)) / 1.15));
          const outT = ease.out(clamp01((local - SWAP_AT) / 0.8));
          c.card.position.set(
            lerp(c.from.x, c.slot.x, inT) + outT * view.w * 0.85,
            lerp(c.from.y, c.slot.y, inT) + outT * view.h * 0.45,
            lerp(c.from.z, 0, inT) - outT * 1.4,
          );
          c.card.rotation.z = lerp(c.from.rot, 0, inT) + outT * 0.45;
          c.card.scale.setScalar(lerp(c.from.scale, 1, inT) * (1 - outT * 0.22));
          setCardOpacity(c.card, Math.min(1, inT * 1.5) * (1 - outT));
        });

        // Вторая доска: прилёт с 3.55 с.
        setB.forEach((c) => {
          const inT = ease.out(clamp01((local - (SWAP_AT + 0.25 + c.index * 0.15)) / 1.15));
          c.card.position.set(
            lerp(c.from.x, c.slot.x, inT),
            lerp(c.from.y, c.slot.y, inT),
            lerp(c.from.z, 0, inT),
          );
          c.card.rotation.z = lerp(c.from.rot, 0, inT);
          c.card.scale.setScalar(lerp(c.from.scale, 1, inT));
          setCardOpacity(c.card, Math.min(1, inT * 1.5));
        });
      },
    };
  },
};

function clamp01(x) {
  return Math.min(1, Math.max(0, x));
}
