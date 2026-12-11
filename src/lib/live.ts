// Мгновенные обновления между частями сайта и вкладками.
//
// Сервер не рассылает события, поэтому данные приходят опросом. Но многие
// изменения делает сам человек — открыл чат, прочитал уведомления, — и ждать
// из-за них следующего тика опроса не нужно: источник знает, что данные
// устарели, и объявляет об этом. Подписчики делают внеочередной запрос.
//
// Канал один на вид данных: «уведомления», «чаты». Вкладки слушают друг
// друга через BroadcastChannel — прочитать чат в одном окне значит снять
// плашку в остальных.

export type LiveChannel = "notifications" | "chats";

const PREFIX = "pinly:live:";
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
  return () => {
    bc?.removeEventListener("message", handler);
    window.removeEventListener(PREFIX + channel, handler);
  };
}
