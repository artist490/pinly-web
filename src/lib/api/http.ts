// Транспорт одного слоя: REST-клиент к Python-бэкенду (backend/*) через
// same-origin rewrites из next.config.ts. Сессия — httpOnly cookie от сервера,
// здесь только fetch. Всё, что повторялось в каждом эндпоинте (Content-Type,
// разбор 204, ошибка со статусом, сигнал 401), собрано тут.

/** Ошибка HTTP-ответа. Статус нужен вызывающему: 404 = «нет», а не сбой. */
export class ApiError extends Error {
  readonly status: number;
  /**
   * Машинный код причины: роуты Next пишут его в `error`, FastAPI — в `detail`.
   * По нему экран выбирает свой текст (например, email_not_verified), поэтому
   * длинные и чужие строки отсекаются по длине.
   */
  readonly serverMessage?: string;

  constructor(message: string, status: number, serverMessage?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.serverMessage = serverMessage;
  }
}

export function isStatus(err: unknown, status: number): boolean {
  return err instanceof ApiError && err.status === status;
}

const unauthorizedListeners = new Set<() => void>();

/** Подписка на «сессия протухла». Возвращает функцию отписки. */
export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

// 401 = cookie недействителен: сайт должен перейти в анонимный режим.
// Проба сессии сама разбирается с 401, её не трогаем — иначе вход в сайт
// сразу сбрасывал бы состояние.
function reportUnauthorized(res: Response, endpoint: string): void {
  if (res.status === 401 && !endpoint.endsWith("/api/auth/me")) {
    for (const listener of unauthorizedListeners) listener();
  }
}

// Тело ответа ошибки читаем только ради короткого кода причины: длинный или
// чужой текст наружу не выпускаем — в него теоретически может попасть кусок
// ответа провайдера. Свои роуты Next кладут код в `error`, FastAPI — в `detail`.
async function serverMessage(res: Response): Promise<string | undefined> {
  try {
    const body = (await res.json()) as { error?: unknown; detail?: unknown };
    const text =
      typeof body.error === "string"
        ? body.error
        : typeof body.detail === "string"
          ? body.detail
          : undefined;
    return text && text.length <= 300 ? text : undefined;
  } catch {
    return undefined;
  }
}

async function toApiError(res: Response, endpoint: string): Promise<never> {
  reportUnauthorized(res, endpoint);
  throw new ApiError(`api ${res.status}`, res.status, await serverMessage(res));
}

export async function requestJson<T>(input: string, init?: RequestInit): Promise<T> {
  const res = await fetch(input, {
    ...init,
    // Без сигнала запрос мог висеть бесконечно: спиннер оставался, ошибки не
    // было, кнопка «больше не нажимается». 25 с — с запасом под обрез прокси
    // Next (30 с), чтобы таймаут браузера наступал раньше и был понятным.
    signal: init?.signal ?? AbortSignal.timeout(25_000),
    headers: init?.body ? { "Content-Type": "application/json", ...init?.headers } : init?.headers,
  });
  if (!res.ok) await toApiError(res, input);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// multipart: Content-Type не ставим — браузер сам добавляет boundary.
// Тело ответа факультативно: загрузка аватара отвечает 204 без JSON.
export async function requestMultipart<T>(
  input: string,
  body: FormData,
  init?: { signal?: AbortSignal },
): Promise<T> {
  const res = await fetch(input, { method: "POST", body, signal: init?.signal });
  if (!res.ok) await toApiError(res, input);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? (JSON.parse(text) as T) : undefined) as T;
}

/** GET-параметры: undefined и пустые значения в строку не попадают. */
export function queryString(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}
