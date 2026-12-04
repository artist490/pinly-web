"use client";

// Нижняя вкладочная навигация для мобильных (sm+ её скрывает).
// Стеклянная панель у нижней кромки с safe-area под home bar.
// На мобильном в шапке нет текстовой навигации — разделы живут здесь.

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  IconCompass,
  IconFolder,
  IconHeart,
  IconUserPlus,
} from "@/components/ui/Icons";
import { LiquidGlass } from "@/components/ui/LiquidGlass";

const tabs = [
  { href: "/", label: "Главная", icon: IconCompass },
  { href: "/subscriptions", label: "Подписки", icon: IconHeart },
  { href: "/boards", label: "Доски", icon: IconFolder },
  { href: "/groups", label: "Группы", icon: IconUserPlus },
];

export function BottomNav() {
  const pathname = usePathname();
  if (pathname === "/login") return null;

  const isActive = (href: string) =>
    href === "/" ? pathname === "/" : pathname.startsWith(href);

  return (
    <nav
      aria-label="Разделы"
      className="glass-safe-bottom fixed inset-x-0 bottom-0 z-50 sm:hidden"
    >
      {/* Линза: у кромки панели фон преломляется (Chromium), в остальных
          браузерах — обычное матовое стекло из glass-strong. */}
      <LiquidGlass
        strength={26}
        band={18}
        className="glass-strong relative mx-2 flex rounded-3xl pb-1"
      >
        {tabs.map(({ href, label, icon: Icon }) => {
          const active = isActive(href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? "page" : undefined}
              className={`flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-3xl py-1 text-[11px] font-medium transition-colors ${
                active
                  ? "text-accent-strong"
                  : "text-muted hover:text-foreground"
              }`}
            >
              <Icon size={22} />
              {label}
            </Link>
          );
        })}
      </LiquidGlass>
    </nav>
  );
}
