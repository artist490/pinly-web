// Уведомления: личные события (лайк, реакция, сохранение, подписка, комментарий,
// ответ, лайк комментария, события групп).
// Список и счётчик отдаёт бэкенд строго по своей сессии.

import { requestJson } from "@/lib/api/http";
import { announce } from "@/lib/live";

export type NotificationType =
  | "like"
  | "save"
  | "follow"
  | "comment"
  | "inspired"
  | "useful"
  | "want"
  | "mention"
  | "reply"
  | "comment_like"
  | "group_pin"
  | "group_poster"
  | "board_post"
  | "board_invite"
  | "pin_published"
  | "pin_rejected";

export type NotificationItem = {
  id: string;
  type: NotificationType;
  createdAt: number;
  read: boolean;
  actor: { id: string; name: string; avatarUrl: string | null };
  pin: { id: string; title: string | null } | null;
  board: { id: string; title: string | null } | null;
};

export async function apiNotifications(
  signal?: AbortSignal,
): Promise<{ items: NotificationItem[]; unread: number }> {
  return requestJson("/api/notifications", { signal });
}

export async function apiNotificationsCount(signal?: AbortSignal): Promise<number> {
  const data = await requestJson<{ unread: number }>("/api/notifications/count", { signal });
  return data.unread;
}

export async function apiNotificationsReadAll(): Promise<void> {
  await requestJson("/api/notifications/read-all", { method: "POST" });
  // колокольчик в шапке и в других вкладках гаснет сразу
  announce("notifications");
}

/** Типы уведомлений, которыми управляет /settings. */
export type NotificationPrefs = Record<string, boolean>;

export async function apiNotificationPrefs(signal?: AbortSignal): Promise<NotificationPrefs> {
  const data = await requestJson<{ prefs: NotificationPrefs }>("/api/notifications/prefs", {
    signal,
  });
  return data.prefs;
}

export async function apiSetNotificationPrefs(prefs: NotificationPrefs): Promise<NotificationPrefs> {
  const data = await requestJson<{ prefs: NotificationPrefs }>("/api/notifications/prefs", {
    method: "PUT",
    body: JSON.stringify({ prefs }),
  });
  return data.prefs;
}
