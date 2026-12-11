"use client";

// Обзор админки: счётчики по доменам, лента событий за 14 дней, топ пинов
// и авторов, свежие регистрации. Очередь модерации — отдельный раздел.

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiAdminOverview, type AdminOverview } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { Badge, EmptyState, ErrorBanner, StatCard, fmtDate, fmtNum } from "@/components/admin/ui";
import { countLabel } from "@/lib/plural";

export default function AdminOverviewPage() {
  const [data, setData] = useState<AdminOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiAdminOverview(controller.signal)
      .then(setData)
      .catch(() => setError("Не удалось загрузить обзор — бэкенд недоступен или нет прав владельца."));
    return () => controller.abort();
  }, []);

  return (
    <AdminShell section="overview">
      <ErrorBanner text={error} />
      {!data && !error && <p className="text-sm text-muted">Загрузка…</p>}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            <StatCard label="Пользователи" value={data.users.total} hint={`+${data.users.new7d} за 7 дней`} />
            <StatCard label="Пины" value={data.pins.total} hint={`+${data.pins.new7d} за 7 дней`} />
            <StatCard label="Доски" value={data.boards.total} />
            <StatCard label="Группы" value={data.groups.total} hint={data.groups.hidden ? `${data.groups.hidden} скрыто` : undefined} />
            <StatCard label="Комментарии" value={data.comments.total} hint={`+${data.comments.new7d} за 7 дней`} />
            <StatCard label="Лайки" value={data.likes} />
            <StatCard label="Сообщения" value={data.messages} hint={`${fmtNum(data.chats)} чатов`} />
            <StatCard label="События за 7 дней" value={data.events7d} hint={`${fmtNum(data.visitors7d)} уникальных посетителей`} />
          </div>

          {(data.reportsOpen > 0 || data.appealsOpen > 0 || data.users.blocked > 0 || data.pins.hidden > 0 || data.jobs.failed > 0) && (
            <div className="mt-6 flex flex-wrap gap-2">
              {data.reportsOpen > 0 && (
                <Link href="/admin/moderation" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-danger px-4 text-sm font-semibold text-white hover:opacity-90">
                  Открытых жалоб: {data.reportsOpen}
                </Link>
              )}
              {data.appealsOpen > 0 && (
                <Link href="/admin/moderation" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-danger px-4 text-sm font-semibold text-white hover:opacity-90">
                  Апелляций: {data.appealsOpen}
                </Link>
              )}
              {data.users.blocked > 0 && (
                <Link href="/admin/users?status=blocked" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover">
                  Заблокировано аккаунтов: {data.users.blocked}
                </Link>
              )}
              {data.pins.hidden > 0 && (
                <Link href="/admin/pins?status=hidden" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover">
                  Скрытых пинов: {data.pins.hidden}
                </Link>
              )}
              {data.jobs.failed > 0 && (
                <Link href="/admin/jobs?status=failed" className="inline-flex min-h-11 items-center gap-2 rounded-full bg-surface-card px-4 text-sm font-semibold hover:bg-surface-hover">
                  Упавших задач: {data.jobs.failed}
                </Link>
              )}
            </div>
          )}

          <div className="mt-10 grid gap-8 lg:grid-cols-2">
            <section aria-label="Активность за 14 дней">
              <h2 className="text-lg font-bold">Активность за 14 дней</h2>
              {data.daily.length === 0 ? (
                <EmptyState text="Событий пока нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {data.daily.map((d) => {
                    const max = Math.max(...data.daily.map((x) => x.visit), 1);
                    return (
                      <li key={d.day} className="flex items-center gap-3 text-sm">
                        <span className="w-24 shrink-0 text-muted">{d.day}</span>
                        <span className="h-3 rounded-full bg-accent-fill" style={{ width: `${Math.max(2, (d.visit / max) * 100)}%` }} aria-hidden />
                        <span className="shrink-0">
                          {countLabel(d.visit, "визит", "визита", "визитов")} · {countLabel(d.pinView, "показ пина", "показа пина", "показов пина")}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            <section aria-label="Топ пинов">
              <h2 className="text-lg font-bold">Топ пинов по лайкам</h2>
              {data.topPins.length === 0 ? (
                <EmptyState text="Пинов пока нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {data.topPins.map((pin) => (
                    <li key={pin.id} className="flex items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <Link href={`/pin/${pin.id}`} className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong hover:underline">
                        {pin.title || pin.id}
                      </Link>
                      <Badge>{countLabel(pin.likes, "лайк", "лайка", "лайков")}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section aria-label="Топ авторов">
              <h2 className="text-lg font-bold">Топ авторов</h2>
              {data.topAuthors.length === 0 ? (
                <EmptyState text="Авторов пока нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {data.topAuthors.map((author) => (
                    <li key={author.id} className="flex items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <Link href={`/profile/${author.id}`} className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong hover:underline">
                        {author.name}
                      </Link>
                      <Badge>{countLabel(author.pins, "пин", "пина", "пинов")}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section aria-label="Свежие регистрации">
              <h2 className="text-lg font-bold">Свежие регистрации</h2>
              {data.recentUsers.length === 0 ? (
                <EmptyState text="Пользователей пока нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {data.recentUsers.map((u) => (
                    <li key={u.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <Link href={`/admin/users/${u.id}`} className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong hover:underline">
                        {u.name}
                      </Link>
                      <span className="truncate text-muted">{u.email}</span>
                      <span className="text-xs text-muted">{fmtDate(u.createdAt)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </AdminShell>
  );
}
