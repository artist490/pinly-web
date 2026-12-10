// Таймлайн ролика: сцены, подписи, финальный блок.
// Всё время внутри сцены задано в секундах и масштабируется под формат.

export const SHOTS = [
  {
    id: 'hero',
    dur: 4.2,
    captions: [{ t: 0.7, out: 3.7, text: 'Увидели идею?', cls: 'center' }],
  },
  {
    id: 'save',
    dur: 5.8,
    captions: [{ t: 0.9, out: 5.2, text: 'Сохраняйте то, что нравится', cls: 'lead' }],
  },
  {
    id: 'wall',
    dur: 6.0,
    captions: [
      { t: 0.9, out: 5.3, text: 'Ремонт, ужин, поездка, новый образ\n— всё в одном месте', cls: 'lead' },
    ],
  },
  {
    id: 'board',
    dur: 6.0,
    captions: [
      { t: 0.6, out: 3.0, text: 'Соберите доску для каждой мечты', cls: 'lead' },
      { t: 0.5, out: 3.1, text: 'Ремонт в спальне', cls: 'board' },
      { t: 3.6, out: 5.8, text: 'Поездка в горы', cls: 'board' },
    ],
  },
  {
    id: 'share',
    dur: 4.0,
    captions: [{ t: 0.5, out: 3.5, text: 'Покажите, а не объясняйте', cls: 'lead' }],
  },
  {
    id: 'final',
    dur: 4.0,
    captions: [],
    finale: { logo: 0.35, word: 0.75, slogan: 1.25, cta: 1.7 },
  },
];

export const MASTER_DURATION = SHOTS.reduce((sum, s) => sum + s.dur, 0); // 30 с

// Форматы: длительность в секундах и размер кадра.
export const FORMATS = {
  master: { w: 1920, h: 1080, duration: MASTER_DURATION },
  vertical: { w: 1080, h: 1920, duration: MASTER_DURATION / 2 },
  square: { w: 1080, h: 1080, duration: MASTER_DURATION / 2 },
  '4k': { w: 3840, h: 2160, duration: MASTER_DURATION },
};
