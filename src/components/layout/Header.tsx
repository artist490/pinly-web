"use client";

// Шапка: логотип, поиск, навигация, меню пользователя. Липкая, белая.
// Регионы — свои файлы рядом (SearchBar, NavLinks, UnreadBadges,
// CreateButton, UserMenu), здесь только сборка и Suspense-границы: каждый
// регион читает динамический хук, поэтому без пререндера не обходится.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";
import { LogoMark } from "@/components/ui/LogoMark";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { CreateButton } from "@/components/layout/CreateButton";
import { NavLinks } from "@/components/layout/NavLinks";
import { SearchBar } from "@/components/layout/SearchBar";
import { MessagesLink, NotificationBell } from "@/components/layout/UnreadBadges";
import { UserMenu } from "@/components/layout/UserMenu";
import { LiquidGlass } from "@/components/ui/LiquidGlass";

// Поле поиска вместе решением «показывать ли его»: usePathname внутри
// Suspense-дыры, а не в шапке — статический шелл PPR-страниц не должен читать
// адрес, иначе билд падает с CLIENT_HOOK_DYNAMIC.
function SearchSlot() {
  const pathname = usePathname();
  // На странице поиска поле своё, в строке с результатами: два одинаковых
  // ввода на одном экране — это два места, где искать, а не одно.
  if (pathname === "/search") return <div aria-hidden className="min-w-0 flex-1" />;
  return <SearchBar />;
}

export function Header() {
  return (
    <LiquidGlass
      as="header"
      strength={18}
      band={16}
      className="glass-strong sticky top-0 z-50 border-x-0 border-t-0"
    >
      <div className="mx-auto flex w-full max-w-shell-wide items-center gap-3 px-4 py-2">
        <Link href="/" aria-label="Pinly — на главную" className="flex min-h-11 shrink-0 items-center gap-2">
          <LogoMark className="h-9 w-9 text-accent-strong" />
          <span className="hidden text-lg font-extrabold tracking-tight text-foreground sm:block">
            Pinly
          </span>
        </Link>
        <Suspense
          fallback={
            <div
              aria-hidden
              className="h-11 w-11 shrink-0 rounded-full bg-surface sm:max-w-xl sm:flex-1"
            />
          }
        >
          <SearchSlot />
        </Suspense>
        {/* Правая часть: навигация, затем утилиты (тема, сообщения, уведомления),
            затем действия (создать пин, меню). Группы разделены по роли. */}
        <nav className="flex shrink-0 items-center gap-2 sm:gap-3">
          {/* На мобильном текстовой навигации нет: строка не вмещает
              логотип + поиск + две ссылки + три кнопки. Профили и доски
              доступны из меню пользователя, лента — по логотипу. */}
          <div className="hidden items-center gap-1 sm:flex">
            <Suspense fallback={<div className="h-9 w-[168px]" aria-hidden />}>
              <NavLinks />
            </Suspense>
          </div>
          <span aria-hidden className="mx-1 hidden h-6 w-px bg-border-soft sm:block" />
          <div className="flex items-center gap-1">
            <ThemeToggle />
            <Suspense fallback={null}>
              <MessagesLink />
            </Suspense>
            <Suspense fallback={null}>
              <NotificationBell />
            </Suspense>
          </div>
          <div className="flex items-center gap-2">
            <Suspense fallback={null}>
              <CreateButton />
            </Suspense>
            <Suspense fallback={<div className="h-11 w-11" aria-hidden />}>
              <UserMenu />
            </Suspense>
          </div>
        </nav>
      </div>
    </LiquidGlass>
  );
}
