"use client";

// Два способа расписаться ссылкой: нативный sheet ОС и буфер обмена.
// Доступность первого known только в момент клика (на сервере navigator нет,
// а проверка в разметке дала бы несовпадение гидрации), поэтому выбор
// остаётся обработчику, а здесь — только сами операции.

export function copyToClipboard(text: string): boolean {
  // Clipboard API существует только в защищённом контексте (https или
  // localhost). На стенде по LAN-адресу (http://192.168.x.x:3000)
  // navigator.clipboard отсутствует, а прежний код всё равно возвращал
  // «скопировано»: отказ тонул в промисе, который никто не ждал, и до
  // запасного пути дело не доходило.
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).catch(() => {
      // права не дали — пробуем старым способом, пока жив user activation
      legacyCopy(text);
    });
    return true;
  }
  return legacyCopy(text);
}

function legacyCopy(text: string): boolean {
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    // вне экрана: иначе страница дёргается к полю и обратно
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    // execCommand удалён (или его нет): копировать нечем, вызывающий покажет
    // честное «браузер не дал скопировать»
    return false;
  }
}

/** Открыть системный sheet; null — нативного шеринга нет, зовите deeplink. */
export function nativeShare(opts: { title: string; text?: string; url: string }): boolean {
  if (!navigator.share) return false;
  navigator.share(opts).catch(() => undefined); // пользователь закрыл окно — не ошибка
  return true;
}

/** Адрес текущей страницы — только из обработчика, не из рендера. */
export function currentPageUrl(): string {
  return window.location.href;
}
