// Транспорт до провайдера эмбеддингов для node-скриптов (index-pins,
// probe-embeddings). Формы запросов берутся из embeddings-wire.mjs — тот же
// источник правды, что у TS-провайдера сайта, поэтому формат не может
// разойтись между сайтом и индексатором.

import { join } from "node:path";
import {
  imageRequests,
  parseVectors,
  TASK_PASSAGE,
  TASK_QUERY,
  textBody,
} from "../src/lib/server/providers/embeddings-wire.mjs";
import { apiKey, loadEnv } from "./env.mjs";

/** Куда пишется векторный индекс — общий путь у индексатора и пробника. */
export const STORE_PATH = join(process.cwd(), ".cache", "vectors.json");

// Сайт, с которого скрипты берут пины и картинки: тот же /api/feed и /api/img,
// что видят пользователи (нужен запущенный npm start или npm run dev).
// Функция, а не константа: .env.local подгружается только внутри embedClient().
export const siteBase = () => process.env.INDEX_BASE_URL ?? "http://localhost:3000";

/** Локальные векторы (по умолчанию) или внешний шлюз (EMBED_BACKEND=api).
 *  Имя без префикса use: eslint принимает его за React-хук. */
function isLocalBackend(env) {
  const backend = (env.EMBED_BACKEND ?? "").trim().toLowerCase();
  return !["api", "routerai", "remote"].includes(backend);
}

export async function embedClient() {
  const env = await loadEnv();
  const key = apiKey(env);
  const local = isLocalBackend(env);
  const config = local
    ? {
        backend: "local",
        // Python-бэкенд держит веса ruCLIP и отдаёт векторы сайту
        baseUrl: env.ACCOUNTS_BACKEND_URL ?? "http://127.0.0.1:8000",
        // должно совпадать с backend/embeddings.py (embed_model/embed_dimensions)
        model: env.EMBED_MODEL ?? "local-ruclip-b32-int8",
        dimensions: Number(env.EMBED_DIMENSIONS ?? 512),
        visionModel: null,
        key: "",
      }
    : {
        backend: "api",
        baseUrl: env.EMBED_BASE_URL ?? env.VOYAGE_BASE_URL ?? "https://routerai.ru/api/v1",
        model: env.EMBED_MODEL ?? "cohere/embed-5-fast",
        dimensions: Number(env.EMBED_DIMENSIONS ?? 1024),
        visionModel: env.VISION_MODEL ?? "google/gemini-2.5-flash",
        key,
      };

  async function post(path, body) {
    const res = await fetch(`${config.baseUrl}${path}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(60000),
    });
    if (!res.ok) throw new Error(`${path} ${res.status}: ${(await res.text()).slice(0, 200)}`);
    return res.json();
  }

  /** Запрос к локальному API векторов (backend/routers/embeddings.py). */
  async function localPost(path, body) {
    const headers = {};
    if (env.PINLY_EMBED_TOKEN) headers["x-pinly-embed"] = env.PINLY_EMBED_TOKEN;
    const isJson = typeof body === "string";
    if (isJson) headers["Content-Type"] = "application/json";
    const res = await fetch(`${config.baseUrl}${path}`, {
      method: "POST",
      headers,
      body,
      // батч из 32 текстов на CPU — это секунды, не миллисекунды
      signal: AbortSignal.timeout(180000),
    });
    if (!res.ok) throw new Error(`${path} ${res.status}: ${(await res.text()).slice(0, 200)}`);
    return res.json();
  }

  /** data-URL → байты: локальный API принимает файл, а не строку. */
  function dataUrlBytes(dataUrl) {
    const match = /^data:([^;,]+)(;base64)?,(.*)$/s.exec(dataUrl);
    if (!match) throw new Error("не data-URL");
    const [, mime, base64, rest] = match;
    if (!base64) return { mime, bytes: Buffer.from(decodeURIComponent(rest)) };
    return { mime, bytes: Buffer.from(rest, "base64") };
  }

  /**
   * Текстовые векторы батчем. Задача по умолчанию — passage: индексатор
   * складывает в хранилище документы, а не запросы. Без dimensions — если
   * провайдер их не знает.
   */
  async function texts(list, task = TASK_PASSAGE) {
    if (local) {
      const out = [];
      for (let i = 0; i < list.length; i += 32) {
        const chunk = list.slice(i, i + 32);
        const payload = await localPost("/api/embeddings/text", JSON.stringify({ texts: chunk }));
        const vectors = payload.vectors ?? [];
        if (vectors.length !== chunk.length) {
          throw new Error(`локальные векторы: вернулось ${vectors.length} из ${chunk.length}`);
        }
        out.push(...vectors);
      }
      return out;
    }
    try {
      const withDims = await post(
        "/embeddings",
        textBody(config.model, list, config.dimensions, true, task),
      );
      return parseVectors(withDims, list.length, config.dimensions);
    } catch (err) {
      // Matryoshka-трюк: режем вектор сами
      if (!/ 400\b/.test(err.message)) throw err;
      const plain = await post(
        "/embeddings",
        textBody(config.model, list, config.dimensions, false),
      );
      return parseVectors(plain, list.length, config.dimensions);
    }
  }

  // Формат запроса с картинкой в документации не описан: перебираем варианты,
  // победителя помним на весь прогон и ставим первым.
  let workingFormat = null;

  // Шлюз принимает в /embeddings только строки и data-URL токенизирует как
  // текст (косинус «картинка ↔ та же строка» = 1.0 на трёх моделях). Поэтому
  // картинка сначала переводится в описание vision-моделью, а вектор считается
  // уже по описанию — так же, как это делает сайт (providers/vision.ts).
  const CAPTION_PROMPT =
    "Опиши изображение для поиска по картинкам: 1–2 предложения. Назови главные " +
    "объекты, цвета, материал, стиль и обстановку. Без вступлений и оценок — " +
    "только описание.";

  async function caption(dataUrl) {
    const payload = await post("/chat/completions", {
      model: config.visionModel,
      max_tokens: 160,
      messages: [
        {
          role: "user",
          content: [
            { type: "text", text: CAPTION_PROMPT },
            { type: "image_url", image_url: { url: dataUrl } },
          ],
        },
      ],
    });
    const text = payload?.choices?.[0]?.message?.content?.trim();
    if (!text) throw new Error("vision: пустой ответ");
    return text;
  }

  /** Вектор картинки: локально — vision-башня напрямую, в api — через описание. */
  async function image(dataUrl, task = TASK_PASSAGE) {
    if (local) {
      const { mime, bytes } = dataUrlBytes(dataUrl);
      const form = new FormData();
      form.append("file", new Blob([bytes], { type: mime }), "image");
      const payload = await localPost("/api/embeddings/image", form);
      if (!payload.vector) throw new Error("локальные векторы: пустой вектор картинки");
      return payload.vector;
    }
    const description = await caption(dataUrl);
    const [vector] = await texts([description], task);
    return vector;
  }

  /** По одному запросу на каждый вариант: что именно принимает провайдер. */
  async function probeImage(dataUrl, task = TASK_QUERY) {
    if (local) {
      try {
        const vector = await image(dataUrl);
        return [
          { format: "local-image", path: "/api/embeddings/image", ok: true, dim: vector.length },
        ];
      } catch (err) {
        return [
          { format: "local-image", path: "/api/embeddings/image", ok: false, error: err.message },
        ];
      }
    }
    const requests = imageRequests(config.model, [dataUrl], config.dimensions, task);
    const results = [];
    for (const request of requests) {
      try {
        const vectors = parseVectors(await post(request.path, request.body), 1, config.dimensions);
        if (request.textOnly) {
          results.push({
            format: request.format,
            path: request.path,
            ok: false,
            error: "принят, но вернул текстовый вектор от data-URL — картинка не кодируется",
          });
          continue;
        }
        workingFormat = request.format;
        results.push({ format: request.format, path: request.path, ok: true, dim: vectors[0].length });
      } catch (err) {
        results.push({ format: request.format, path: request.path, ok: false, error: err.message });
      }
    }
    return results;
  }

  return {
    config,
    post,
    texts,
    caption,
    image,
    probeImage,
    format: () => (local ? "local-image" : workingFormat),
  };
}

export function cosine(a, b) {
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
