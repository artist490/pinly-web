// Подпись картинки через nemotron-3.5-super-vl:free (crowllm.com/v1).
//
// Модель мультимодальная: принимает текст + картинку, возвращает текст.
// Используется для генерации подписи к картинкам (для поиска).
//
// Настройки из env:
//   CROWLLM_API_KEY   — bearer-токен (обязателен)
//   CROWLLM_BASE_URL  — базовый URL (по умолчанию https://crowllm.com/v1)
//   CROWLLM_MODEL     — имя модели (по умолчанию nemotron-3.5-super-vl:free)

const BASE_URL = process.env.CROWLLM_BASE_URL ?? "https://crowllm.com/v1";
const MODEL = process.env.CROWLLM_MODEL ?? "nemotron-3.5-super-vl:free";
const API_KEY = process.env.CROWLLM_API_KEY;
const TIMEOUT_MS = 45_000;

// Промт держим в одном месте: подпись, сделанная для запроса-фото, и подпись
// при индексации должны описывать картинку одинаково, иначе их векторы
// разъезжаются по стилю и поиск теряет точность.
const PROMPT =
  "Опиши изображение для поиска по картинкам: 1–2 предложения. Назови главные " +
  "объекты, цвета, материал, стиль и обстановку. Без вступлений и оценок — " +
  "только описание.";

export function visionEnabled(): boolean {
  return Boolean(API_KEY);
}

export function visionModel(): string {
  return MODEL;
}

/** Описание картинки по data-URL. Бросает при отказе провайдера. */
export async function captionImage(dataUrl: string): Promise<string> {
  if (!API_KEY) throw new Error("CROWLLM_API_KEY не задан");

  const res = await fetch(`${BASE_URL}/chat/completions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${API_KEY}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      model: MODEL,
      max_tokens: 160,
      messages: [
        {
          role: "user",
          content: [
            { type: "text", text: PROMPT },
            { type: "image_url", image_url: { url: dataUrl } },
          ],
        },
      ],
    }),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });

  if (!res.ok) {
    const detail = (await res.text().catch(() => "")).slice(0, 200);
    throw new Error(`vision ${res.status}: ${detail}`);
  }

  const payload = (await res.json()) as {
    choices?: Array<{ message?: { content?: string } }>;
  };
  const text = payload.choices?.[0]?.message?.content?.trim();
  if (!text) throw new Error("vision: пустой ответ");
  return text;
}
