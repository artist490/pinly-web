"use client";

// Клиентская часть карточки: id приходит пропсом из серверной страницы.

// Карточка пользователя в админке: счётчики, последние пины и комментарии,
// доски и группы, действия над аккаунтом.

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiAdminUserAction, apiAdminUserDetail, type AdminUserAction, type AdminUserDetail } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, Badge, EmptyState, ErrorBanner, StatCard, fmtDate } from "@/components/admin/ui";
import { Avatar } from "@/components/ui/Avatar";
import { ConfirmDialog } from "@/components/ui/Confirm";
import { pinImageUrl } from "@/lib/pin";
import { countLabel } from "@/lib/plural";

export function AdminUserDetail({ id }: { id: string }) {
  const [user, setUser] = useState<AdminUserDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleted, setDeleted] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiAdminUserDetail(id, controller.signal)
      .then(setUser)
      .catch(() => setError("Пользователь не найден или нет прав владельца."));
    return () => controller.abort();
  }, [id]);

  const act = async (action: AdminUserAction) => {
    if (busy || !user) return;
    setBusy(true);
    setError(null);
    try {
      await apiAdminUserAction(user.id, action);
      if (action === "delete") {
        setDeleted(true);
      } else {
        const fresh = await apiAdminUserDetail(user.id);
        setUser(fresh);
      }
    } catch {
      setError("Не удалось применить действие.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <AdminShell section="users">
      <Link href="/admin/users" className="text-sm font-semibold text-accent-strong hover:underline">
        ← Все пользователи
      </Link>
      <ErrorBanner text={error} />

      {deleted && (
        <p className="mt-6 text-sm text-muted">
          Аккаунт удалён. <Link href="/admin/users" className="font-semibold text-accent-strong hover:underline">Вернуться к списку</Link>
        </p>
      )}

      {!user && !error && !deleted && <p className="mt-6 text-sm text-muted">Загрузка…</p>}

      {user && !deleted && (
        <>
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <Avatar url={user.avatarUrl} size={64} />
            <div className="min-w-0">
              <h2 className="flex flex-wrap items-center gap-2 text-xl font-extrabold">
                {user.displayName}
                {user.isBlocked && <Badge tone="danger">заблокирован</Badge>}
                {!user.emailVerified && <Badge>без подтверждения</Badge>}
              </h2>
              <p className="mt-1 text-sm text-muted">
                {user.email} · зарегистрирован {fmtDate(user.createdAt)}
              </p>
              <p className="mt-1 text-xs text-muted">id: {user.id}</p>
            </div>
          </div>

          <div className="mt-6 flex flex-wrap gap-2">
            {user.isBlocked ? (
              <ActionButton onClick={() => act("unblock")} disabled={busy}>Разблокировать</ActionButton>
            ) : (
              <ActionButton onClick={() => act("block")} disabled={busy}>Заблокировать</ActionButton>
            )}
            {user.emailVerified ? (
              <ActionButton onClick={() => act("unverify")} disabled={busy}>Снять подтверждение почты</ActionButton>
            ) : (
              <ActionButton onClick={() => act("verify")} disabled={busy}>Подтвердить почту</ActionButton>
            )}
            <ActionButton danger onClick={() => setConfirmDelete(true)} disabled={busy}>Удалить аккаунт</ActionButton>
          </div>

          <div className="mt-8 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatCard label="Пины" value={user.counts.pins} />
            <StatCard label="Доски" value={user.counts.boards} />
            <StatCard label="Комментарии" value={user.counts.comments} />
            <StatCard label="Подписчики" value={user.counts.followers} hint={`подписок: ${user.counts.following}`} />
            <StatCard label="Лайки" value={user.counts.likes} />
            <StatCard label="Группы" value={user.counts.groups} />
            <StatCard label="Чаты" value={user.counts.chats} />
          </div>

          <div className="mt-10 grid gap-8 lg:grid-cols-2">
            <section aria-label="Последние пины">
              <h3 className="text-lg font-bold">Последние пины</h3>
              {user.recentPins.length === 0 ? (
                <EmptyState text="Пинов нет." />
              ) : (
                <ul className="mt-4 grid grid-cols-3 gap-3">
                  {user.recentPins.map((pin) => (
                    <li key={pin.id}>
                      <Link href={`/pin/${pin.id}`} className="block overflow-hidden rounded-2xl bg-surface-card">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={pinImageUrl(pin)} alt={pin.alt || pin.title} className="aspect-[4/5] w-full object-cover" loading="lazy" />
                      </Link>
                      <p className="mt-1 truncate text-xs text-muted">{pin.title}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section aria-label="Последние комментарии">
              <h3 className="text-lg font-bold">Последние комментарии</h3>
              {user.recentComments.length === 0 ? (
                <EmptyState text="Комментариев нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {user.recentComments.map((c) => (
                    <li key={c.id} className="rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <p className="line-clamp-3">{c.text}</p>
                      <p className="mt-1 text-xs text-muted">
                        <Link href={`/pin/${c.pinId}`} className="hover:text-accent-strong hover:underline">пин</Link> · {fmtDate(c.createdAt)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section aria-label="Доски пользователя">
              <h3 className="text-lg font-bold">Доски</h3>
              {user.boards.length === 0 ? (
                <EmptyState text="Досок нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {user.boards.map((b) => (
                    <li key={b.id} className="flex items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <Link href={`/board/${b.id}`} className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong hover:underline">
                        {b.title}
                      </Link>
                      {b.isSecret && <Badge>секретная</Badge>}
                      <span className="text-xs text-muted">{fmtDate(b.createdAt)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section aria-label="Группы пользователя">
              <h3 className="text-lg font-bold">Группы</h3>
              {user.groups.length === 0 ? (
                <EmptyState text="Групп нет." />
              ) : (
                <ul className="mt-4 space-y-2">
                  {user.groups.map((g) => (
                    <li key={g.id} className="flex items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                      <Link href={`/group/${g.id}`} className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong hover:underline">
                        {g.title}
                      </Link>
                      <Badge>{g.role}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <p className="mt-8 text-sm text-muted">
            Публичный профиль:{" "}
            <Link href={`/profile/${user.id}`} className="font-semibold text-accent-strong hover:underline">
              {countLabel(1, "открыть", "открыть", "открыть")}
            </Link>
          </p>
        </>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title="Удалить аккаунт?"
        body={user ? `Аккаунт ${user.email} и все его данные будут стёрты безвозвратно (152-ФЗ). Действие нельзя отменить.` : ""}
        confirmLabel="Удалить аккаунт"
        onConfirm={() => {
          setConfirmDelete(false);
          void act("delete");
        }}
        onCancel={() => setConfirmDelete(false)}
      />
    </AdminShell>
  );
}
