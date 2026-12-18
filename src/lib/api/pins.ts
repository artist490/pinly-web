// Свои пины (backend/pins.py).

import type { Pin, PinProcessing } from "@/lib/pin";
import { requestJson, requestMultipart } from "@/lib/api/http";

export type NewPinForm = {
  // носители по порядку: первый станет обложкой. Один файл — обычный пин,
  // несколько — слайды, среди них может быть видео.
  files: File[];
  sizes: { width: number; height: number }[];
  title: string;
  description: string;
  category: string;
  tags: string[];
};

export async function apiCreatePin(form: NewPinForm): Promise<Pin> {
  const fd = new FormData();
  // parts в порядке слайдов: сервер не знает имён полей, он знает порядок
  for (const file of form.files) {
    fd.append("files", file, file.name);
  }
  fd.set("sizes", JSON.stringify(form.sizes.map((s) => ({ width: s.width, height: s.height }))));
  fd.set("title", form.title);
  fd.set("description", form.description);
  fd.set("category", form.category);
  fd.set("tags", form.tags.join(","));
  const first = form.sizes[0];
  if (first) {
    fd.set("width", String(first.width));
    fd.set("height", String(first.height));
  }
  return (await requestMultipart<{ pin: Pin }>("/api/pins", fd)).pin;
}

// ключи совпадают с pydantic-моделью бэкенда (snake_case)
export async function apiCreatePinFromUrl(body: {
  sourceUrl: string;
  title: string;
  description: string;
  category: string;
  tags: string[];
  width: number;
  height: number;
}): Promise<Pin> {
  const data = await requestJson<{ pin: Pin }>("/api/pins/from-url", {
    method: "POST",
    body: JSON.stringify({
      source_url: body.sourceUrl,
      title: body.title,
      description: body.description,
      category: body.category,
      tags: body.tags,
      width: body.width,
      height: body.height,
    }),
  });
  return data.pin;
}

export type SaveFromUrlResult = { pin: Pin; duplicate: boolean };

/** «Сохранить по ссылке»: сервер сам читает страницу и достаёт обложку,
 *  название, источник и лицензию (backend/pagereader.py). */
export async function saveFromUrl(body: {
  pageUrl: string;
  title?: string;
  description?: string;
  category?: string;
  tags?: string[];
}): Promise<SaveFromUrlResult> {
  const data = await requestJson<{ pin: Pin; duplicate?: boolean }>("/api/pins/from-url", {
    method: "POST",
    body: JSON.stringify({
      page_url: body.pageUrl,
      title: body.title ?? "",
      description: body.description ?? "",
      category: body.category ?? "",
      tags: body.tags ?? [],
      width: 0,
      height: 0,
    }),
  });
  return { pin: data.pin, duplicate: Boolean(data.duplicate) };
}

export async function apiUpdatePin(
  pinId: string,
  patch: { title?: string; description?: string; category?: string; tags?: string[] },
): Promise<Pin> {
  const data = await requestJson<{ pin: Pin }>(`/api/pins/${pinId}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
  return data.pin;
}

// Трекер отложенной публикации: состояние шагов обработки своего пина.
// Отдаёт и карточку пина — превью на странице доступно владельцу до публикации.
export type PinProcessingPayload = PinProcessing & { pin: Pin };

export async function apiGetPinProcessing(
  pinId: string,
  signal?: AbortSignal,
): Promise<PinProcessingPayload> {
  return requestJson<PinProcessingPayload>(`/api/pins/${pinId}/processing`, { signal });
}

/** Повторный проход после ошибки обработки (статус failed). */
export async function apiRetryPinProcessing(pinId: string): Promise<PinProcessingPayload> {
  return requestJson<PinProcessingPayload>(`/api/pins/${pinId}/retry-processing`, {
    method: "POST",
  });
}

/** Свои пины в любом статусе — профиль владельца. */
export async function apiMyPins(signal?: AbortSignal): Promise<Pin[]> {
  const data = await requestJson<{ pins: Pin[] }>("/api/my-pins", { signal });
  return data.pins;
}

export async function apiDeletePin(pinId: string): Promise<void> {
  await requestJson(`/api/pins/${pinId}`, { method: "DELETE" });
}
