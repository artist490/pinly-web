// Векторное хранилище: .cache/vectors.json — пины с эмбеддингами.
// Для демо-масштаба (сотни–тысячи пинов) JSON + полный перебор с
// косинусной близостью быстрее и проще любой векторной БД.

import { readFile, stat } from "node:fs/promises";
import { join } from "node:path";
import type { Pin } from "@/lib/pin";
import { EMBEDDING_MODEL } from "@/lib/server/providers/embeddings";

const STORE_PATH = join(process.cwd(), ".cache", "vectors.json");
// Сид для переноса между машинами: в git лежат только пины с внешними URL.
// Локальный индекс (кэш), если он есть и не пуст, всегда важнее сида.
const SEED_PATH = join(process.cwd(), "shared", "vectors.seed.json");

// Векторы разных моделей (и размерностей) несовместимы для cosine, поэтому
// хранилище помнит имя модели напрямую: «version + dim» различить две модели
// с одинаковой размерностью не могли. Несовместимое хранилище считаем пустым
// и переиндексируем (npm run index).
//
// 4 — центрирование: из векторов вычтен средний вектор индекса (means), запрос
// центрируется тем же средним. У CLIP-эмбеддингов есть общее смещение, из-за
// которого несвязанные тексты дают косинус ~0.49 и ранжирование сплющено;
// после центрирования разброс «хорошее совпадение ↔ случайное» вырос вчетверо
// (0.11 → 0.48 на индексе проекта).
const STORE_VERSION = 4;

/** Чем проиндексирован пин: текстом или самой картинкой. */
export type VectorKind = "text" | "image";

type VectorItem = { pin: Pin; vector: number[]; kind: VectorKind };
// means — средние векторы по видам (text/image). Нужны, чтобы центрировать
// запрос так же, как центрирован индекс; без них сравнение бессмысленно.
type Store = {
  version: number;
  model: string;
  dim: number;
  means?: Record<string, number[]>;
  items: VectorItem[];
};

let memory: Store | null = null;
// Отпечаток файла (mtime + размер), из которого собран memory: Python пишет
// vectors.json при обработке нового пина и реиндексации, и Next обязан
// увидеть изменения без перезапуска.
let memoryStamp: string | null = null;

function emptyStore(): Store {
  return { version: STORE_VERSION, model: EMBEDDING_MODEL.name, dim: EMBEDDING_MODEL.dim, items: [] };
}

// Индекс версии 4 подразумевает центрирование: из векторов вычтен средний
// вектор вида, запрос центрируется тем же средним. Старый/неполный файл мог
// сохраниться без means (или с частичными means) — тогда векторы сырые, а
// пороги центрированной шкалы дают пустую выдачу. Центрируем недостающие виды
// в памяти (файл не переписываем): addCentering-логика идемпотентна, виды с
// уже готовым средним и виды с <2 векторами не трогаем.
function ensureCentered(store: Store): Store {
  const means: Record<string, number[]> = { ...(store.means ?? {}) };
  let changed = false;
  for (const kind of ["text", "image"] as VectorKind[]) {
    if (means[kind]?.length) continue;
    const rows = store.items.filter((it) => it.kind === kind && it.vector?.length > 0);
    if (rows.length < 2) {
      if (means[kind]) {
        delete means[kind];
        changed = true;
      }
      continue;
    }
    const dim = rows[0].vector.length;
    const mean = new Array<number>(dim).fill(0);
    for (const it of rows) {
      const len = Math.min(dim, it.vector.length);
      for (let i = 0; i < len; i++) mean[i] += it.vector[i];
    }
    for (let i = 0; i < dim; i++) mean[i] /= rows.length;
    means[kind] = mean;
    changed = true;
    for (const it of rows) it.vector = center(it.vector, mean);
  }
  return changed ? { ...store, means, items: store.items } : store;
}

type StoreRead = { store: Store | null; stamp: string | null; broken: boolean };

async function readStore(path: string): Promise<StoreRead> {
  try {
    const [text, info] = await Promise.all([readFile(path, "utf8"), stat(path)]);
    const stamp = `${info.mtimeMs}:${info.size}`;
    try {
      const parsed = JSON.parse(text) as Partial<Store>;
      const compatible =
        parsed.version === STORE_VERSION &&
        parsed.model === EMBEDDING_MODEL.name &&
        parsed.dim === EMBEDDING_MODEL.dim;
      return {
        store: compatible ? ensureCentered(parsed as Store) : null,
        stamp,
        broken: false,
      };
    } catch {
      // файл на месте, но не разобрался — вероятно, идёт запись
      return { store: null, stamp: null, broken: true };
    }
  } catch {
    return { store: null, stamp: null, broken: false }; // файла нет
  }
}

export async function loadStore(): Promise<Store> {
  // Порядок: локальный кэш → сид из shared/. Пустой кэш (свежая база без
  // пинов) не должен прятать сид, поэтому «непустой» проверяется явно.
  const local = await readStore(STORE_PATH);
  if (local.store && local.store.items.length > 0) {
    if (!memory || memoryStamp !== local.stamp) {
      memory = local.store;
      memoryStamp = local.stamp;
    }
    return memory;
  }
  if (local.broken && memory) {
    // файл временно не читается — отдаём последний удачный снимок,
    // а не пустой индекс
    return memory;
  }
  const seed = await readStore(SEED_PATH);
  if (seed.store && seed.store.items.length > 0) {
    memory = seed.store;
    memoryStamp = null;
    return memory;
  }
  memory = local.store ?? emptyStore();
  memoryStamp = local.store ? local.stamp : null;
  return memory;
}

/** Вычесть средний вектор и отнормировать: центрированный запрос к
 *  центрированному индексу. Нет среднего (старый индекс) — вектор как есть. */
export function center(vector: number[], mean?: number[]): number[] {
  if (!mean || mean.length !== vector.length) return vector;
  const shifted = vector.map((v, i) => v - mean[i]);
  const norm = Math.sqrt(shifted.reduce((sum, v) => sum + v * v, 0));
  return norm === 0 ? shifted : shifted.map((v) => v / norm);
}

function normalize(vector: number[]): number[] {
  const norm = Math.sqrt(vector.reduce((sum, v) => sum + v * v, 0));
  return norm === 0 ? vector : vector.map((v) => v / norm);
}

export function cosine(a: number[], b: number[]): number {
  let dot = 0;
  let na = 0;
  let nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  const denom = Math.sqrt(na) * Math.sqrt(nb);
  return denom === 0 ? 0 : dot / denom;
}

// Ближайшие пины к вектору запроса, исключая excludeId. Один пин может стоять
// в индексе дважды (вектор по тексту и по картинке), поэтому берём лучший
// score на пин: иначе в выдаче появляются одинаковые карточки.
//
// Сортировка только по top-K, а не по всему списку: на индексе в тысячи
// векторов полный sort — лишние O(n·log n) на каждый запрос ленты, а нужны
// лишь первые k. Держим мини-кучу на k элементов (простой массив, k мал).
export async function searchVectors(
  queryVector: number[],
  topK: number,
  excludeId?: string,
  queryKind: VectorKind = "text",
  opts: { kinds?: VectorKind[]; minScore?: number; centeredQuery?: boolean } = {},
): Promise<Array<{ pin: Pin; score: number; kind: VectorKind }>> {
  const store = await loadStore();
  // Запрос центрируется средним своего вида: текстовый — mean.text,
  // картинка (поиск по фото) — mean.image. Готовый (уже центрированный)
  // запрос — например, сумма векторов вкуса — не центрируем повторно.
  const query = opts.centeredQuery
    ? normalize(queryVector)
    : center(queryVector, store.means?.[queryKind]);
  const best = new Map<string, { pin: Pin; score: number; kind: VectorKind }>();
  for (const it of store.items) {
    if (it.pin.id === excludeId) continue;
    if (opts.kinds && !opts.kinds.includes(it.kind)) continue;
    if (opts.minScore !== undefined && it.kind !== queryKind) {
      // порог задан для пары «запрос ↔ вид кандидата» самим вызывающим
    }
    const score = cosine(query, it.vector);
    if (opts.minScore !== undefined && score < opts.minScore) continue;
    const current = best.get(it.pin.id);
    if (!current || score > current.score) best.set(it.pin.id, { pin: it.pin, score, kind: it.kind });
  }
  const all = [...best.values()];
  if (all.length <= topK) return all.sort((a, b) => b.score - a.score);
  return partialTopK(all, topK).sort((a, b) => b.score - a.score);
}

// Мини-куча на topK: O(n·log k) вместо O(n·log n). Куча хранит k лучших,
// её корень — худший из них; при обходе кандидат сравнивается только с ним.
type Scored = { pin: Pin; score: number; kind: VectorKind };

function partialTopK(items: Scored[], k: number): Scored[] {
  const heap: Scored[] = [];

  const siftDown = (i: number) => {
    for (;;) {
      const l = 2 * i + 1;
      const r = l + 1;
      let worst = i;
      if (l < heap.length && heap[l].score < heap[worst].score) worst = l;
      if (r < heap.length && heap[r].score < heap[worst].score) worst = r;
      if (worst === i) return;
      [heap[i], heap[worst]] = [heap[worst], heap[i]];
      i = worst;
    }
  };

  for (const item of items) {
    if (heap.length < k) {
      heap.push(item);
      // всплытие вверх: родитель должен быть не лучше ребёнка
      let i = heap.length - 1;
      while (i > 0) {
        const parent = (i - 1) >> 1;
        if (heap[parent].score <= heap[i].score) break;
        [heap[parent], heap[i]] = [heap[i], heap[parent]];
        i = parent;
      }
    } else if (item.score > heap[0].score) {
      heap[0] = item;
      siftDown(0);
    }
  }
  return heap;
}
