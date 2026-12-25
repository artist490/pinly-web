// Инлайновые SVG-иконки интерфейса (без внешних зависимостей).
//
// Один стиль на всём наборе: сетка 24, скругления в углах и концах линий,
// контур без заливки. На мелких размерах (≤16 px) штрих чуть толще, чтобы
// линии не терялись на экране; на крупных — тоньше, и иконка выглядит
// легче. Имена и пропсы не меняются, поэтому импорты по проекту остаются
// как были.

type IconProps = { size?: number; className?: string };

function base(size: number, className?: string) {
  return {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: size <= 16 ? 2 : 1.75,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true,
  };
}

export function IconSearch({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="11" cy="11" r="7" />
      <path d="m16.2 16.2 4.3 4.3" />
    </svg>
  );
}

export function IconHeart({
  size = 16,
  className,
  filled = false,
}: IconProps & { filled?: boolean }) {
  return (
    <svg {...base(size, className)} fill={filled ? "currentColor" : "none"}>
      <path d="M12 20.2c-.3 0-.6-.1-.8-.3C6.3 16.1 3 13.3 3 9.4 3 6.8 5 5 7.3 5c1.7 0 3.1.9 4.7 2.6C13.6 5.9 15 5 16.7 5 19 5 21 6.8 21 9.4c0 3.9-3.3 6.7-8.2 10.5-.2.2-.5.3-.8.3Z" />
    </svg>
  );
}

// Кнопочная булавка: головка, плечики и тонкая игла — так читается «пин».
export function IconPin({ size = 24, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M7.5 4.5h9l-1.1 5.2 2.1 2.6v1.2H6.5v-1.2l2.1-2.6-1.1-5.2Z" />
      <path d="M12 13.5V20" />
    </svg>
  );
}

export function IconImage({ size = 28, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <rect x="3" y="4.5" width="18" height="15" rx="4" />
      <circle cx="8.6" cy="9.4" r="1.6" />
      <path d="m3.8 16.4 4.6-4.5a1.2 1.2 0 0 1 1.7 0l3 3 1.2-1.2a1.2 1.2 0 0 1 1.7 0l4.2 4.1" />
    </svg>
  );
}

export function IconCamera({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M8.6 6.5 9.9 4.8h4.2l1.3 1.7H19a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8.5a2 2 0 0 1 2-2h3.6Z" />
      <circle cx="12" cy="13" r="3.3" />
    </svg>
  );
}

export function IconFolder({ size = 24, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5h3.6c.6 0 1.1.25 1.5.7l1 1.1c.4.45.9.7 1.5.7h5.4A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5v-10Z" />
    </svg>
  );
}

export function IconCompass({ size = 24, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="12" r="9" />
      <path d="m15.4 8.6-1.9 4.9-4.9 1.9 1.9-4.9 4.9-1.9Z" />
    </svg>
  );
}

export function IconInbox({ size = 24, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M3 13.5 5.4 6.6A2 2 0 0 1 7.3 5h9.4a2 2 0 0 1 1.9 1.4L21 13.5V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3.5Z" />
      <path d="M3 13.5h4.6l1.2 2.2h6.4l1.2-2.2H21" />
    </svg>
  );
}

export function IconQuestion({ size = 24, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.6 9.5a2.4 2.4 0 1 1 3.4 2.2c-.6.3-1 .9-1 1.6v.4" />
      <path d="M12 17.2h.01" />
    </svg>
  );
}

export function IconArrowLeft({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M19 12H5" />
      <path d="m11.5 18.5-6.5-6.5 6.5-6.5" />
    </svg>
  );
}

export function IconChevronDown({ size = 12, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="m6.5 9.5 5.5 5.5 5.5-5.5" />
    </svg>
  );
}

export function IconCheck({ size = 12, className }: IconProps) {
  return (
    <svg {...base(size, className)} strokeWidth={3}>
      <path d="m5 12.5 4.5 4.5L19 7.5" />
    </svg>
  );
}

export function IconPlus({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)} strokeWidth={2.5}>
      <path d="M12 5v14" />
      <path d="M5 12h14" />
    </svg>
  );
}

export function IconDownload({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 4v11.5" />
      <path d="m7.5 11 4.5 4.5 4.5-4.5" />
      <path d="M5 20h14" />
    </svg>
  );
}

export function IconShare({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3.5v11.5" />
      <path d="m7.5 7.5 4.5-4.5 4.5 4.5" />
      <path d="M8 10.5H6.5a2 2 0 0 0-2 2V18a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-5.5a2 2 0 0 0-2-2H16" />
    </svg>
  );
}

export function IconLink({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M10 13a5 5 0 0 0 7.07 0l2.12-2.12a5 5 0 0 0-7.07-7.07L11 4.93" />
      <path d="M14 11a5 5 0 0 0-7.07 0L4.81 13.12a5 5 0 0 0 7.07 7.07L13 19.07" />
    </svg>
  );
}

export function IconPencil({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M4 20h3.8L19.2 8.6a2.4 2.4 0 0 0-3.4-3.4L4.4 16.2V20Z" />
      <path d="m13.5 7 3.5 3.5" />
    </svg>
  );
}

export function IconTrash({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M4 7h16" />
      <path d="M9.5 7V5.5c0-.8.7-1.5 1.5-1.5h2c.8 0 1.5.7 1.5 1.5V7" />
      <path d="M6.5 7l.9 11.1A2 2 0 0 0 9.4 20h5.2a2 2 0 0 0 2-1.9L17.5 7" />
      <path d="M10.2 11v5.5M13.8 11v5.5" />
    </svg>
  );
}

export function IconComment({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M20 11.5c0 4.1-3.6 7.5-8 7.5-1.2 0-2.3-.2-3.3-.6L4 19.5l1.2-3.6C4.5 14.7 4 13.2 4 11.5 4 7.4 7.6 4 12 4s8 3.4 8 7.5Z" />
    </svg>
  );
}

export function IconUserPlus({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="9.5" cy="8" r="4" />
      <path d="M3 20c0-3.6 2.9-6.5 6.5-6.5S16 16.4 16 20" />
      <path d="M19 8v6M16 11h6" />
    </svg>
  );
}

export function IconUserCheck({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="9.5" cy="8" r="4" />
      <path d="M3 20c0-3.6 2.9-6.5 6.5-6.5S16 16.4 16 20" />
      <path d="m16 11.5 2 2 3.5-4" />
    </svg>
  );
}

export function IconLock({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <rect x="5" y="11" width="14" height="9.5" rx="2.5" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
      <path d="M12 15v2" />
    </svg>
  );
}

export function IconBell({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M6 9.5a6 6 0 1 1 12 0c0 4.8 1.9 6.3 1.9 6.3H4.1S6 14.3 6 9.5Z" />
      <path d="M10.2 19.2a2 2 0 0 0 3.6 0" />
    </svg>
  );
}

export function IconEye({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M2.5 12S5.8 6 12 6s9.5 6 9.5 6-3.3 6-9.5 6S2.5 12 2.5 12Z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

export function IconEyeOff({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M9.9 5.1A9.6 9.6 0 0 1 12 4.8c6.3 0 9.5 7.2 9.5 7.2a16.6 16.6 0 0 1-2.4 3.5M6.4 6.6A16.9 16.9 0 0 0 2.5 12s3.3 7.2 9.5 7.2a9.4 9.4 0 0 0 4.6-1.2" />
      <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
      <path d="m3 3 18 18" />
    </svg>
  );
}

// Пузырь личных сообщений: скруглённый контур с хвостиком у левого низа.
export function IconMessage({ size = 20, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M4 7.5A3.5 3.5 0 0 1 7.5 4h9A3.5 3.5 0 0 1 20 7.5v6A3.5 3.5 0 0 1 16.5 17H9.5L5 20.5V17.2A3.5 3.5 0 0 1 4 13.5v-6Z" />
    </svg>
  );
}

// Ещё: три точки в ряд — меню действий страницы пина.
export function IconMore({ size = 20, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="5.5" cy="12" r="1.35" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.35" fill="currentColor" stroke="none" />
      <circle cx="18.5" cy="12" r="1.35" fill="currentColor" stroke="none" />
    </svg>
  );
}

// Флаг: жалоба на работу.
export function IconFlag({ size = 20, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M6 21V4" />
      <path d="M6 4.6h9.6l-1.8 3.4 1.8 3.4H6" />
    </svg>
  );
}

// Код: скобки вставки фрагмента кода (кнопка «Встроить»).
export function IconCode({ size = 20, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M8.5 7 4 12l4.5 5M15.5 7 20 12l-4.5 5" />
    </svg>
  );
}

export function IconSend({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M21.5 2.5 10.5 13.5" />
      <path d="M21.5 2.5 14.6 21.2a.5.5 0 0 1-.9 0L10.5 13.5 2.8 9.9a.5.5 0 0 1 0-.9L21.5 2.5Z" />
    </svg>
  );
}

export function IconUser({ size = 20, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="7.8" r="4.3" />
      <path d="M19.5 20.5v-1.6a4.4 4.4 0 0 0-4.4-4.4H8.9a4.4 4.4 0 0 0-4.4 4.4v1.6" />
    </svg>
  );
}

// Стрелки карусели: листать слайды должны и те, кто пользуется мышью или
// клавиатурой, а не только пальцем.
export function IconChevronLeft({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M14.5 6 8.5 12l6 6" />
    </svg>
  );
}

export function IconChevronRight({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="m9.5 6 6 6-6 6" />
    </svg>
  );
}

// Солнце и луна для переключателя темы: тот же штрих и скругления, что и у
// остального набора.
export function IconSun({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" />
    </svg>
  );
}

export function IconMoon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M20.5 14.3A8.5 8.5 0 0 1 9.7 3.5a8.5 8.5 0 1 0 10.8 10.8Z" />
    </svg>
  );
}

// Монитор — «системная тема»: третье состояние переключателя, когда выбор
// отдан операционной системе.
export function IconMonitor({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <rect x="2.5" y="4" width="19" height="13" rx="2" />
      <path d="M8.5 20.5h7M12 17v3.5" />
    </svg>
  );
}

export function IconPlay({ size = 16, className }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
      <path d="M8 5.6v12.8c0 .7.8 1.1 1.4.7l9.9-6.4a.8.8 0 0 0 0-1.4L9.4 4.9C8.8 4.5 8 4.9 8 5.6Z" />
    </svg>
  );
}

export function IconPause({ size = 16, className }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
      <rect x="6" y="5" width="4.2" height="14" rx="1.4" />
      <rect x="13.8" y="5" width="4.2" height="14" rx="1.4" />
    </svg>
  );
}

// Снежинка: шесть лучей с короткими боковыми ветками. Обводка, а не заливка —
// в отличие от мыши, снежинка симметрична, и тонкий контур на мелком размере
// читается лучше силуэта (силуэт слипается в точку).
export function IconSnowflake({ size = 16, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 2v20M12 12 3.5 7M12 12l8.5-5M12 12 3.5 17M12 12l8.5 5" />
      <path d="M12 5.5 9.5 3M12 5.5 14.5 3M12 18.5 9.5 21M12 18.5l2.5 2.5" />
      <path d="M5.4 9.2 4 6M5.4 9.2 2 9.6M18.6 14.8 20 18M18.6 14.8 22 14.4" />
      <path d="M5.4 14.8 4 18M5.4 14.8 2 14.4M18.6 9.2 20 6M18.6 9.2 22 9.6" />
    </svg>
  );
}


export function IconSettings({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M4 7h9M17 7h3M4 17h3M11 17h9" />
      <circle cx="15" cy="7" r="2" />
      <circle cx="9" cy="17" r="2" />
    </svg>
  );
}
