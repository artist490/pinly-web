"use client";

// Стартовый экран на время первой загрузки: документ и шрифты приезжают под
// непрозрачной заставкой, поэтому страница не «собирается на глазах».
// Фазами управляет инлайн-скрипт в layout.tsx через data-splash на <html>:
// "on" — заставка видна, идёт вход; "burst" — выход; "hidden" — заставка
// ушла. Без JS сайт заперт не будет: экран остаётся скрытым.
//
// Два разных языка движения:
//   • вне сезона — рой летучих мышей разлетается из центра (Хэллоуин);
//   • в сезон — снег идёт слоями с параллаксом, логотип материализуется,
//     подпись собирается по буквам. Радиальный «взрыв» снежинок читался как
//     фейерверк, а не как снегопад: снег падает, а не вылетает из точки.

import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { LogoMark } from "@/components/ui/LogoMark";
import { IconBat, IconSnowflake } from "@/components/ui/Icons";
import { Intro } from "@/components/onboarding/Intro";
import { introSeen, markIntroSeen } from "@/lib/onboarding";
import { seasonActive, applySeasonParam } from "@/lib/season";

type Particle = { angle: number; dist: number; size: number; delay: number };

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

function makeSwarm(): Particle[] {
  const count = 11;
  return Array.from({ length: count }, (_, i) => ({
    angle: (i * 360) / count + (Math.random() * 28 - 14),
    dist: 220 + Math.random() * 220,
    size: 28 + Math.random() * 20,
    delay: Math.random() * 160,
  }));
}

const WORD = "PINLY";

export function Splash() {
  const [particles, setParticles] = useState<Particle[] | null>(null);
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
    // Сезон решаем на клиенте и только один раз: дата устройства не совпадает
    // с серверной, а гидрация иначе ругалась бы на расхождение разметки.
    const id = window.setTimeout(() => {
      applySeasonParam(window.location.search);
      const active = seasonActive();
      setSeason(active);
      // Снег нужен уже в фазе "on" — он идёт всё время, пока экран виден,
      // а не вылетает в момент выхода. Поэтому генерируем сразу, не дожидаясь
      // data-splash="burst".
      if (active) setSnow(makeSnow());
    }, 0);
    return () => window.clearTimeout(id);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    // Гидрация может случиться позже, чем скрипт успеет сменить фазу
    // (быстрый load при медленной гидрации) — тогда рой выпускаем сразу.
    if (root.dataset.splash === "burst" || root.dataset.splash === "hidden") {
      const timer = setTimeout(() => setParticles(makeSwarm()), 0);
      return () => clearTimeout(timer);
    }
    const observer = new MutationObserver(() => {
      if (root.dataset.splash === "burst" || root.dataset.splash === "hidden") {
        observer.disconnect();
        setParticles(makeSwarm());
      }
    });
    observer.observe(root, { attributes: true, attributeFilter: ["data-splash"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!particles) return;
    // самый долгий полёт: задержка до 160 мс + 1.6 с анимации, с запасом
    const timer = setTimeout(() => setParticles(null), 2800);
    return () => clearTimeout(timer);
  }, [particles]);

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
      {/* Вне сезона — прежний рой мышей. В сезон его нет: снег идёт слоями
          всё время, а не вылетает из центра. */}
      {!season && particles && (
        <div className="bats-burst" aria-hidden="true">
          {particles.map((m, i) => (
            <span
              key={i}
              className="bat-fly"
              style={
                {
                  "--angle": `${m.angle}deg`,
                  "--dist": `${m.dist}px`,
                  "--size": `${m.size}px`,
                  "--delay": `${m.delay}ms`,
                } as CSSProperties
              }
            >
              <IconBat className="bat-icon" />
            </span>
          ))}
        </div>
      )}
    </>
  );
}
