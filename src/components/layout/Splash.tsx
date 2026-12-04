"use client";

// Стартовый экран на время первой загрузки: документ и шрифты приезжают под
// непрозрачной заставкой, поэтому страница не «собирается на глазах».
// Фазами управляет инлайн-скрипт в layout.tsx через data-splash на <html>:
// "on" — заставка видна, логотип пульсирует; "burst" — из неё вылетает рой
// летучих мышей, заставка ещё держится; "hidden" — заставка тает. Без JS сайт заперт
// не будет: экран просто остаётся скрытым (виден при "on" и "burst").

import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { LogoMark } from "@/components/ui/LogoMark";
import { IconBat } from "@/components/ui/Icons";
import { Intro } from "@/components/onboarding/Intro";
import { introSeen, markIntroSeen } from "@/lib/onboarding";

type Bat = { angle: number; dist: number; size: number; delay: number };

function makeSwarm(): Bat[] {
  const count = 11;
  return Array.from({ length: count }, (_, i) => ({
    angle: (i * 360) / count + (Math.random() * 28 - 14),
    dist: 220 + Math.random() * 220,
    size: 28 + Math.random() * 20,
    delay: Math.random() * 160,
  }));
}

export function Splash() {
  const [bats, setBats] = useState<Bat[] | null>(null);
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
    const root = document.documentElement;
    // Гидрация может случиться позже, чем скрипт успеет сменить фазу
    // (быстрый load при медленной гидрации) — тогда рой выпускаем сразу.
    if (root.dataset.splash === "burst" || root.dataset.splash === "hidden") {
      const timer = setTimeout(() => setBats(makeSwarm()), 0);
      return () => clearTimeout(timer);
    }
    const observer = new MutationObserver(() => {
      if (root.dataset.splash === "burst" || root.dataset.splash === "hidden") {
        observer.disconnect();
        setBats(makeSwarm());
      }
    });
    observer.observe(root, { attributes: true, attributeFilter: ["data-splash"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!bats) return;
    // самый долгий полёт: задержка до 160 мс + 1.6 с анимации, с запасом
    const timer = setTimeout(() => setBats(null), 2800);
    return () => clearTimeout(timer);
  }, [bats]);

  return (
    <>
      {intro && <Intro onDone={finishIntro} />}
      <div className="splash" aria-hidden="true">
        <span className="splash-badge">
          <LogoMark className="splash-logo" priority />
        </span>
        <span className="splash-word">Pinly</span>
      </div>
      {bats && (
        <div className="bats-burst" aria-hidden="true">
          {bats.map((m, i) => (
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
