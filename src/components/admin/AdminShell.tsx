"use client";

// Каркас админки: гейт владельца, шапка с навигацией по разделам и счётчики
// открытых жалоб/апелляций в пунктах меню. Доступ определяет бэкенд
// (require_admin): не владелец получит 403 уже на запросе, поэтому
// фронтовский гейт — только экономия клика, а не защита.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { apiAdminAppeals, apiAdminReports } from "@/lib/api/moderation";
import { useUser } from "@/lib/state/session";
import { SignInGate } from "@/components/ui/SignInGate";

export type AdminSection = "overview" | "moderation" | "users" | "pins" | "groups" | "comments" | "jobs" | "system";

const SECTIONS: { id: AdminSection; label: string; href: string }[] = [
  { id: "overview", label: "Обзор", href: "/admin" },
  { id: "moderation", label: "Модерация", href: "/admin/moderation" },
  { id: "users", label: "Пользователи", href: "/admin/users" },
  { id: "pins", label: "Пины", href: "/admin/pins" },
  { id: "groups", label: "Группы", href: "/admin/groups" },
  { id: "comments", label: "Комментарии", href: "/admin/comments" },
  { id: "jobs", label: "Задачи", href: "/admin/jobs" },
  { id: "system", label: "Система", href: "/admin/system" },
];

export function AdminShell({ section, children }: { section: AdminSection; children: ReactNode }) {
  const { user, ready, enabled } = useUser();
  const pathname = usePathname();
  const [denied, setDenied] = useState(false);
  const [reportsCount, setReportsCount] = useState(0);
  const [appealsCount, setAppealsCount] = useState(0);

  useEffect(() => {
    if (!user) return;
    const controller = new AbortController();
    apiAdminReports(controller.signal)
      .then((list) => {
        setReportsCount(list.length);
        setDenied(false);
      })
      .catch(() => setDenied(true));
    apiAdminAppeals(controller.signal)
      .then((list) => setAppealsCount(list.length))
      .catch(() => undefined);
    return () => controller.abort();
  }, [user, pathname]);

  if (!ready || !enabled) return null;
  if (!user)
    return (
      <SignInGate
        title="Админка"
        hint="Панель владельца доступна после входа."
      />
    );
  if (denied)
    return (
      <main className="mx-auto w-full max-w-shell-text px-4 py-10 text-center">
        <h1 className="text-2xl font-extrabold">Админка</h1>
        <p className="mt-2 text-sm text-muted">
          Панель доступна только владельцу сайта (email из PINLY_OWNER_EMAIL).
        </p>
        <Link href="/" className="mt-4 inline-block text-sm font-semibold text-accent-strong hover:underline">
          Вернуться в ленту
        </Link>
      </main>
    );

  return (
    <main className="mx-auto w-full max-w-shell px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold">Админка</h1>
          <p className="mt-1 text-sm text-muted">
            {user.email} · владелец сайта
          </p>
        </div>
        <Link href="/" className="text-sm font-semibold text-accent-strong hover:underline">
          На сайт
        </Link>
      </div>

      <nav aria-label="Разделы админки" className="mt-6 flex flex-wrap gap-2">
        {SECTIONS.map((item) => {
          const active = item.id === section;
          const badge =
            item.id === "moderation" && reportsCount + appealsCount > 0
              ? reportsCount + appealsCount
              : 0;
          return (
            <Link
              key={item.id}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={
                active
                  ? "inline-flex min-h-11 items-center gap-2 rounded-full bg-foreground px-4 text-sm font-semibold text-background"
                  : "inline-flex min-h-11 items-center gap-2 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover"
              }
            >
              {item.label}
              {badge > 0 && (
                <span className="rounded-full bg-danger px-2 py-0.5 text-xs font-bold text-white">
                  {badge}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className="mt-8">{children}</div>
    </main>
  );
}
