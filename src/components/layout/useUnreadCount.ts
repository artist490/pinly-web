"use client";

// Опрос счётчика непрочитанного для шапки: у колокольчика уведомлений и у
// конверта сообщений механика одна, разные только эндпоинты.
// Счётчик обновляется раз в 45 секунд и при смене страницы — непрочитанных
// всегда видно ровно столько, сколько их есть, но без отдельного запроса на
// каждый переход.

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { apiChatsUnread } from "@/lib/api/chats";
import { apiNotificationsCount } from "@/lib/api/notifications";
import { useUser } from "@/lib/state/session";

const POLL_MS = 45_000;

// Эндпоинты выбираются по ключу из модульной таблицы, а не приходят
// параметром-функцией: параметр менялся бы по ссылке на каждом рендере и
// перезапускал опрос.
const ENDPOINTS = {
  notifications: apiNotificationsCount,
  chats: apiChatsUnread,
} as const;

export function useUnreadCount(endpoint: keyof typeof ENDPOINTS) {
  const { user, ready, enabled } = useUser();
  const pathname = usePathname();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!ready || !enabled || !user) return;
    let alive = true;

    const load = () => {
      // Скрытая вкладка не опрашивает сервер: человек не смотрит на счётчик,
      // а запросы продолжают идти. При возврате на вкладку — сразу обновляем.
      if (document.hidden) return;
      ENDPOINTS[endpoint]()
        .then((n) => {
          if (alive) setUnread(n);
        })
        .catch(() => undefined); // бэкенд мигнул — просто не мигаем
    };

    load();
    const timer = setInterval(load, POLL_MS);

    // Возврат на вкладку и смена страницы: счётчик должен быть свежим, но
    // интервал при этом не перезапускается.
    const onVisible = () => {
      if (!document.hidden) load();
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      alive = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [ready, enabled, user, endpoint]);

  // Смена страницы — отдельный эффект: он только просит обновить счётчик.
  // Путь сравниваем с предыдущим через ref, чтобы не дублировать загрузку
  // первого рендера (её уже сделал основной эффект).
  const lastPath = useRef(pathname);
  useEffect(() => {
    if (lastPath.current === pathname) return;
    lastPath.current = pathname;
    if (!ready || !enabled || !user || document.hidden) return;
    ENDPOINTS[endpoint]()
      .then(setUnread)
      .catch(() => undefined);
  }, [pathname, ready, enabled, user, endpoint]);

  return { unread, visible: ready && enabled && !!user };
}
