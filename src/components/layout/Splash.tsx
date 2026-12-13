"use client";

// Стартовый экран на время первой загрузки: документ и шрифты приезжают под
// непрозрачной заставкой, поэтому страница не «собирается на глазах».
// Фазами управляет инлайн-скрипт в layout.tsx через data-splash на <html>:
// "on" — заставка видна, идёт вход; "burst" — выход; "hidden" — заставка
// ушла. Без JS сайт заперт не будет: экран остаётся скрытым.
//
// Анимация заставки — только снег в сезон: идёт слоями с параллаксом
// над экраном, логотип материализуется, подпись собирается по буквам.
// Радиальный «взрыв» снежинок читался как фейерверк, а не как снегопад:
// снег падает, а не вылетает из точки.

import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { LogoMark } from "@/components/ui/LogoMark";
import { IconSnowflake } from "@/components/ui/Icons";
import { Intro } from "@/components/onboarding/Intro";
import { introSeen, markIntroSeen } from "@/lib/onboarding";
import { SEASON_CHANGED_EVENT, SEASON_OFF_KEY, seasonActive, applySeasonParam } from "@/lib/season";

// Снежинка в заставке. Слой (0 — дальний, 2 — ближний) задаёт размер,
// прозрачность и скорость: дальние мельче и медленнее, ближние крупнее и
// быстрее. Это и есть параллакс — без него снег выглядит плоской стеной.
type SplashFlake = {
  left: number;
  size: number;
  delay: number;
  duration: number;
  drift: number;
  opacity: number;
  layer: number;
  /** Стартовая позиция по вертикали, vh: снег уже идёт, а не начинается с нуля */
  from: number;
};

const FLAKES_PER_LAYER = [16, 10, 5];

function makeSnow(): SplashFlake[] {
  return FLAKES_PER_LAYER.flatMap((count, layer) =>
    Array.from({ length: count }, () => {
      // Дальний слой: 5–9 px, 0.25–0.45, 18–28 с. Ближний: 14–22 px, 0.5–0.8, 7–12 с.
      const t = layer / 2;
      return {
        left: Math.random() * 100,
        size: 5 + t * 9 + Math.random() * (3 + t * 5),
        // Отрицательная задержка = анимация уже идёт: к первому кадру снег
        // распределён по всему экрану, а не сыплется сверху одной стеной.
        // Без этого заставка на 1.5 с выглядела пустой.
        delay: -(Math.random() * (26 - t * 12)),
        duration: 26 - t * 12 + Math.random() * (10 - t * 4),
        drift: (Math.random() * 2 - 1) * (30 + t * 60),
        opacity: 0.22 + t * 0.28 + Math.random() * 0.14,
        layer,
        from: Math.random() * 100,
      };
    }),
  );
}

const WORD = "PINLY";

export function Splash() {
  const [snow, setSnow] = useState<SplashFlake[] | null>(null);
  // Сезон решается на клиенте: дата устройства — источник истины, а на сервере
  // она чужая. До гидрации false, и сезонный слой не рисуется вовсе.
  const [season, setSeason] = useState(false);
  // Вступление вместо простой заставки — только у первого визита на устройстве.
  const [intro, setIntro] = useState(false);
  const finishIntro = useCallback(() => {
    setIntro(false);
    // Флаг ставим только когда вступление действительно доиграло: иначе
    // StrictMode в dev успевает пометить его и отменить показ.
    markIntroSeen();
    // Onboarding слушает событие и после вступления показывает подсказки
    window.dispatchEvent(new Event("pinly:intro:done"));
  }, []);

  useEffect(() => {
    if (introSeen()) return;
    // На экране входа анимация задерживала бы вход, а после регистрации
    // вступление включится само (см. signup/page.tsx). Страница подтверждения
    // QR — тоже не место для заставки: она пришла из камеры на пару секунд.
    if (/^\/(login|signup|qr)(\/|$)/.test(window.location.pathname)) {
      markIntroSeen();
      return;
    }
    // Сам слой включаем следующим кадром — прямой setState в эффекте даёт
    // лишний каскадный рендер.
    const id = window.setTimeout(() => { markIntroSeen(); setIntro(true); }, 0);
    return () => window.clearTimeout(id);
  }, []);

  useEffect(() => {
    // Сезон решаем на клиенте: дата устройства не совпадает с серверной, а
    // гидрация иначе ругалась бы на расхождение разметки.
    const root = document.documentElement;
    // Снег заставки живёт только пока заставка на экране. При повторном заходе
    // в той же сессии splash-init.js ставит data-splash="skipped": ни экрана,
    // ни фона за ним нет, и сгенерированный слой — просто мусор поверх страницы
    // (z-index 85), который переживал выключатель сезона.
    const splashRunning = () => root.dataset.splash === "on";
    const id = window.setTimeout(() => {
      applySeasonParam(window.location.search);
      const active = seasonActive();
      setSeason(active);
      // Снег нужен уже в фазе "on" — он идёт всё время, пока экран виден,
      // а не вылетает в момент выхода. Поэтому генерируем сразу, не дожидаясь
      // data-splash="burst".
      if (active && splashRunning()) setSnow(makeSnow());
    }, 0);

    // Выключатель в настройках и ?season=off касаются всего снега на сайте,
    // а не только того, что живёт в SeasonSnow: этот слой в другом дереве.
    const onChange = () => {
      const active = seasonActive();
      setSeason(active);
      if (!active) setSnow(null);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === SEASON_OFF_KEY) onChange();
    };
    window.addEventListener(SEASON_CHANGED_EVENT, onChange);
    window.addEventListener("storage", onStorage);

    // Заставка закончилась — снимаем слой: 31 бесконечная CSS-анимация над
    // страницей до конца сессии не нужна никому, а на слабых машинах это
    // заметный расход композитора.
    let clearId = 0;
    const observer = new MutationObserver(() => {
      if (root.dataset.splash !== "hidden" || clearId) return;
      // 0.35 с — столько длится фейд слоя (transition в globals.css):
      // убираем после него, иначе снег обрывается рывком.
      clearId = window.setTimeout(() => setSnow(null), 400);
    });
    observer.observe(root, { attributes: true, attributeFilter: ["data-splash"] });

    return () => {
      window.clearTimeout(id);
      window.clearTimeout(clearId);
      window.removeEventListener(SEASON_CHANGED_EVENT, onChange);
      window.removeEventListener("storage", onStorage);
      observer.disconnect();
    };
  }, []);

  return (
    <>
      {intro && <Intro onDone={finishIntro} />}
      {/* Снег лежит отдельным слоем над заставкой и живёт дольше неё: он
          проявляется, пока экран непрозрачен, и растворяется уже на странице. */}
      {season && snow && (
        <div className="splash-snow" aria-hidden="true">
          {snow.map((f, i) => (
            <span
              key={i}
              className={`splash-flake splash-flake-l${f.layer}`}
              style={
                {
                  "--left": `${f.left}%`,
                  "--size": `${f.size}px`,
                  "--delay": `${f.delay}s`,
                  "--duration": `${f.duration}s`,
                  "--drift": `${f.drift}px`,
                  "--opacity": f.opacity,
                } as CSSProperties
              }
            >
              <IconSnowflake size={f.size} />
            </span>
          ))}
        </div>
      )}
      <div className={season ? "splash splash-ny" : "splash"} aria-hidden="true">
        <span className="splash-badge">
          <LogoMark className="splash-logo" priority />
        </span>
        {season ? (
          // По буквам: подпись собирается, а не возникает целиком. Порядок
          // задаётся задержкой, поэтому каждая буква — отдельный span.
          <span className="splash-word splash-word-split">
            {WORD.split("").map((ch, i) => (
              <span
                key={i}
                className="splash-letter"
                style={{ "--i": i } as CSSProperties}
              >
                {ch}
              </span>
            ))}
          </span>
        ) : (
          <span className="splash-word">Pinly</span>
        )}
      </div>
    </>
  );
}
