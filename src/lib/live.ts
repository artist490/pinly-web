// Мгновенные обновления: канал от сервера и оповещение между частями сайта.
//
// Два источника одного и того же события:
//   1) Сервер (SSE, GET /api/live) — чужое действие: лайк, подписка,
//      сообщение в чат. До этого о нём узнавали опросом раз в 15 секунд,
//      то есть «динамики» не было. Теперь сервер сам будит вкладку.
//   2) Сам человек в этой же вкладке — прочитал чат, открыл уведомления.
//      source знает, что данные устарели, и объявляет об этом, не дожидаясь
//      сети (announce). Вкладки слушают друг друга через BroadcastChannel.
//
// Подписчик ничего не разбирает: событие — это «перечитай свой канал».
// Поэтому формат ленты, права и пагинация остаются в одном месте — в
// обычных GET-запросах, а не дублируются в потоке.
//
// Соединение одно на вкладку и живёт, пока есть подписчики: EventSource
// создаётся первым onLive() и закрывается последним. Переподключение делает
// сам EventSource; после обрыва пропущенные события уже не придут, поэтому
// на открытие канала (ready/open) объявляем каналы заново — подписчики
// догоняют одним запросом.

export type LiveChannel = "notifications" | "chats" | "pins";

const PREFIX = "pinly:live:";
const STREAM_URL = "/api/live";
const channels = new Map<LiveChannel, BroadcastChannel>();

function broadcast(channel: LiveChannel): BroadcastChannel | null {
  if (typeof BroadcastChannel === "undefined") return null;
  let bc = channels.get(channel);
  if (!bc) {
    bc = new BroadcastChannel(PREFIX + channel);
    channels.set(channel, bc);
  }
  return bc;
}

/** Данные канала изменились — подписчики перечитывают их сразу. */
export function announce(channel: LiveChannel): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(PREFIX + channel));
  broadcast(channel)?.postMessage(null);
}

/** Подписка на изменение. Возвращает функцию отписки. */
export function onLive(channel: LiveChannel, handler: () => void): () => void {
  const bc = broadcast(channel);
  bc?.addEventListener("message", handler);
  window.addEventListener(PREFIX + channel, handler);
  retain();
  return () => {
    bc?.removeEventListener("message", handler);
    window.removeEventListener(PREFIX + channel, handler);
    release();
  };
}

// --- серверный поток ---

let stream: EventSource | null = null;
let watchers = 0;
// Последний известный вид события по каналу: по нему решаем, кого будить,
// если в payload пришёл новый kind (неизвестное — будим всё).
const SERVER_KINDS: readonly LiveChannel[] = ["notifications", "chats", "pins"];

function isChannel(value: unknown): value is LiveChannel {
  return typeof value === "string" && (SERVER_KINDS as readonly string[]).includes(value);
}

function retain(): void {
  watchers += 1;
  if (stream || typeof window === "undefined" || typeof EventSource === "undefined") return;
  // cookies сессии уходят same-origin сами: withCredentials не нужен и с ним
  // CORS-режим был бы строже.
  const source = new EventSource(STREAM_URL);
  stream = source;

  source.onmessage = (event: MessageEvent<string>) => {
    let payload: { kind?: unknown } = {};
    try {
      payload = JSON.parse(event.data) as { kind?: unknown };
    } catch {
      return; // битая строка от прокси — не повод ронять вкладку
    }
    if (payload.kind === "ready") {
      // канал поднялся (в том числе после обрыва): догоняем пропущенное
      for (const channel of SERVER_KINDS) announce(channel);
      return;
    }
    const kind = payload.kind;
    if (isChannel(kind)) {
      announce(kind);
      return;
    }
    // Неизвестный вид: будим оба канала. Лучше один лишний GET, чем
    // потерянное уведомление из-за расхождения версий клиента и сервера.
    for (const channel of SERVER_KINDS) announce(channel);
  };

  // onerror не закрываем вручную: EventSource сам переподключается с
  // возрастающей паузой. Если канал отвалился совсем (401, прокси без SSE),
  // страховкой остаётся обычный опрос — он никуда не делся.
}

function release(): void {
  watchers = Math.max(0, watchers - 1);
  if (watchers === 0 && stream) {
    stream.close();
    stream = null;
  }
}

/** Открыт ли поток прямо сейчас. Для тестов и отладки. */
export function streamState(): "idle" | "connecting" | "open" | "closed" {
  if (!stream) return "idle";
  return stream.readyState === EventSource.OPEN
    ? "open"
    : stream.readyState === EventSource.CONNECTING
      ? "connecting"
      : "closed";
}
