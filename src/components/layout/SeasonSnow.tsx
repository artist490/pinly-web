"use client";

// Тонкая обёртка: решает «сезон или нет» на клиенте и передаёт ответ в
// Snowfall. Отдельный компонент, а не логика внутри layout.tsx: layout —
// серверный, дата устройства ему недоступна, а сезон решается по местному
// времени человека (см. src/lib/season.ts).
//
// Слушает SEASON_CHANGED_EVENT: снежинка в настройках должна гасить снег
// сразу, а не после перезагрузки — они в разных деревьях компонентов.

import { useEffect, useState } from "react";
import { Snowfall } from "@/components/layout/Snowfall";
import { SEASON_CHANGED_EVENT, SEASON_CHECK_MS, applySeasonParam, seasonActive } from "@/lib/season";

export function SeasonSnow() {
  // false на сервере и в первом рендере: разметка со снегом на сервере
  // разошлась бы с клиентской (там дата другая), и React ругался бы на
  // несоответствие гидрации.
  const [active, setActive] = useState(false);

  useEffect(() => {
    // ?season=off|on из адреса — до чтения флага, чтобы ссылка работала
    // с первого перехода, а не после перезагрузки.
    applySeasonParam(window.location.search);

    const sync = () => setActive(seasonActive());
    // Отдельным кадром: setState прямо в эффекте даёт лишний каскадный рендер.
    const id = window.setTimeout(sync, 0);
    // Сезон открывается и закрывается по дате устройства: 1 декабря в полночь
    // и 12 января снег должен начаться или закончиться сам, без перезагрузки.
    const tick = window.setInterval(sync, SEASON_CHECK_MS);

    window.addEventListener(SEASON_CHANGED_EVENT, sync);
    // Другая вкладка переключила снег — подхватываем без перезагрузки.
    const onStorage = (e: StorageEvent) => {
      if (e.key === "pinly:season:off") sync();
    };
    window.addEventListener("storage", onStorage);

    return () => {
      window.clearTimeout(id);
      window.clearInterval(tick);
      window.removeEventListener(SEASON_CHANGED_EVENT, sync);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  return <Snowfall active={active} />;
}
