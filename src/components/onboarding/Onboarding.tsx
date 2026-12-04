"use client";

// Онбординг-слой: вступление (первый визит — из Splash, после регистрации —
// отсюда) и пошаговые подсказки. Флаги живут в localStorage
// (src/lib/onboarding.ts), поэтому тур не липнет к каждой загрузке.

import { useCallback, useEffect, useRef, useState } from "react";
import { Intro } from "@/components/onboarding/Intro";
import { Tour } from "@/components/onboarding/Tour";
import { introSeen, markIntroSeen, resetOnboarding, tourDone } from "@/lib/onboarding";

// Страницы, где онбординг мешает делу: формы входа и подтверждение QR с
// телефона. На /qr вступление закрывало бы кнопку «Подтвердить вход» — а
// человек пришёл сюда на несколько секунд.
const AUTH_PAGE = /^\/(login|signup|qr)(\/|$)/;

export function Onboarding() {
  const [intro, setIntro] = useState(false);
  const [tour, setTour] = useState(false);
  const tourTimer = useRef<number | null>(null);

  const scheduleTour = useCallback((delay: number) => {
    if (tourTimer.current !== null) window.clearTimeout(tourTimer.current);
    tourTimer.current = window.setTimeout(() => {
      tourTimer.current = null;
      if (tourDone()) return;
      if (AUTH_PAGE.test(window.location.pathname)) return;
      setTour(true);
    }, delay);
  }, []);

  const finishIntro = useCallback(() => {
    setIntro(false);
    markIntroSeen();
    scheduleTour(350);
  }, [scheduleTour]);

  useEffect(() => {
    // Регистрация сбрасывает флаги: новый аккаунт должен увидеть то же,
    // что и первый визитёр, — вступление, затем подсказки.
    const onReset = () => {
      resetOnboarding();
      // Помечаем сразу: если человек перезагрузит вкладку посреди вступления,
      // оно не начнётся заново и не задержит его во второй раз.
      markIntroSeen();
      if (tourTimer.current !== null) window.clearTimeout(tourTimer.current);
      tourTimer.current = null;
      setTour(false);
      setIntro(true);
    };
    const onIntroDone = () => {
      setIntro(false);
      scheduleTour(350);
    };
    window.addEventListener("pinly:onboarding:reset", onReset);
    window.addEventListener("pinly:intro:done", onIntroDone);
    return () => {
      window.removeEventListener("pinly:onboarding:reset", onReset);
      window.removeEventListener("pinly:intro:done", onIntroDone);
      if (tourTimer.current !== null) window.clearTimeout(tourTimer.current);
    };
  }, [scheduleTour]);

  // Незаконченные подсказки: вступление уже показано, но тур не пройден.
  // Ждём, пока уедет заставка (она одна на сессию), и только потом стартуем.
  useEffect(() => {
    if (tourDone()) return;
    if (!introSeen()) return; // вступление ещё покажет Splash, оно и позовёт тур
    const root = document.documentElement;
    let started = false;
    const maybeStart = () => {
      if (started || tourDone() || AUTH_PAGE.test(window.location.pathname)) return;
      if (root.dataset.intro === "on") return;
      if (
        root.dataset.splash === "hidden" ||
        root.dataset.splash === "skipped" ||
        !root.dataset.splash
      ) {
        started = true;
        scheduleTour(600);
      }
    };
    const timer = window.setTimeout(maybeStart, 600);
    const observer = new MutationObserver(maybeStart);
    observer.observe(root, { attributes: true, attributeFilter: ["data-splash", "data-intro"] });
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
    };
  }, [scheduleTour]);

  return (
    <>
      {intro && <Intro onDone={finishIntro} />}
      {tour && <Tour onDone={() => setTour(false)} />}
    </>
  );
}
