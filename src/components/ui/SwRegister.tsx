"use client";

// Регистрация service worker: после загрузки страницы, чтобы не конкурировать
// с ней за сеть. Ошибка регистрации не мешает работе сайта — это прогрессивное
// улучшение.
//
// Только в продакшене. В dev Turbopack пересобирает чанки при каждом
// перезапуске, а SW отдаёт /_next/static/** из кэша (cache-first): старые
// чанки с тем же именем файла ломают гидрацию — пропадают кнопки шапки,
// аватар и т.п. Поэтому на стенде SW не ставим, а уже установленный снимаем
// вместе с его кэшами, чтобы браузер не залипал на устаревших файлах.

import { useEffect } from "react";

export function SwRegister() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    if (process.env.NODE_ENV !== "production") {
      void (async () => {
        try {
          const regs = await navigator.serviceWorker.getRegistrations();
          await Promise.all(regs.map((reg) => reg.unregister()));
          if ("caches" in window) {
            const keys = await caches.keys();
            await Promise.all(keys.map((key) => caches.delete(key)));
          }
        } catch {
          // Чистка — не обязательна: сайт работает и со старым SW.
        }
      })();
      return;
    }
    navigator.serviceWorker.register("/sw.js").catch(() => undefined);
  }, []);
  return null;
}
