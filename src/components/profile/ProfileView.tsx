"use client";

// Профиль: свой — со входом в редактор (имя, аватар) и своими пинами;
// чужой — публичная страница (PublicProfile). Смена пароля и удаление
// аккаунта живут в настройках (/settings), здесь на них только ссылка.
// Здесь только разбор, чей профиль показан, и содержимое своего.

import Link from "next/link";
import { useEffect, useState } from "react";
import type { Pin } from "@/lib/pin";
import { apiMyPins } from "@/lib/api/pins";
import { onLive } from "@/lib/live";
import { useBoards } from "@/lib/state/boards";
import { useUser } from "@/lib/state/session";
import { boardPinCount, pinCountLabel } from "@/lib/plural";
import { IconCompass, IconLock, IconPencil, IconPlus, IconSettings } from "@/components/ui/Icons";
import { Avatar } from "@/components/ui/Avatar";
import { MasonryGrid } from "@/components/ui/MasonryGrid";
import { AuthorStats } from "@/components/profile/AuthorStats";
import { ProfileEditor } from "@/components/profile/ProfileEditor";
import { PublicProfile } from "@/components/profile/PublicProfile";
import { EmptyIllustration } from "@/components/ui/EmptyIllustration";
import { PhysicsPile } from "@/components/profile/PhysicsPile";

export function ProfileView({ id }: { id: string }) {
  const { user, ready: userReady, enabled } = useUser();
  const { boards, ready: boardsReady } = useBoards();
  const isOwn = user?.id === id;
  const [ownPins, setOwnPins] = useState<Pin[]>([]);
  const [editing, setEditing] = useState(false);

  // Свои загрузки — на профиле тоже должны быть видны. Берём /api/my-pins:
  // там и обрабатывающиеся пины со статусом (публичный список их прячет).
  useEffect(() => {
    if (!isOwn) return;
    const controller = new AbortController();
    let cancelled = false;
    apiMyPins(controller.signal)
      .then((pins) => {
        if (!cancelled) setOwnPins(pins);
      })
      .catch(() => {
        if (!cancelled) setOwnPins([]);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [isOwn, id]);

  // Обработка закончилась в другой вкладке — сетка и бейджи обновляются сами.
  useEffect(() => {
    if (!isOwn) return;
    return onLive("pins", () => {
      apiMyPins()
        .then(setOwnPins)
        .catch(() => undefined);
    });
  }, [isOwn]);

  // Чужой профиль грузится сам внутри PublicProfile.
  if (!userReady) {
    return <p className="py-20 text-center text-sm text-muted">Загрузка…</p>;
  }

  if (!enabled) {
    return (
      <div className="py-20 text-center">
        <p className="grid place-items-center text-muted">
          <IconCompass size={40} />
        </p>
        <p className="mt-3 text-muted">Профили появятся после подключения сервера авторизации.</p>
      </div>
    );
  }

  // Чужой профиль (и анонимный гость) — публичная страница.
  if (!isOwn) return <PublicProfile id={id} />;

  if (editing) return <ProfileEditor onDone={() => setEditing(false)} />;

  const nameShown = user.displayName || "Профиль";

  return (
    <>
    <div className="mx-auto max-w-shell px-4 py-8">
      <header className="profile-hero">
        <div className="flex flex-wrap items-center gap-4">
          <div className="profile-avatar-ring">
            <Avatar name={nameShown} url={user.avatarUrl} size={64} textSize="text-lg" />
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-extrabold sm:text-3xl">{nameShown}</h1>
            <p className="mt-1 text-sm text-muted">{user.email}</p>
          </div>
          <div className="order-last flex w-full items-center gap-2 sm:order-none sm:w-auto">
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="profile-btn profile-btn-quiet flex-1 sm:flex-none"
            >
              <IconPencil size={16} />
              Редактировать профиль
            </button>
            <Link
              href="/settings"
              aria-label="Настройки аккаунта"
              title="Настройки аккаунта"
              className="grid h-11 w-11 shrink-0 place-items-center rounded-full border border-border-soft text-muted transition-colors hover:bg-surface-hover hover:text-foreground"
            >
              <IconSettings size={18} />
            </Link>
          </div>
        </div>
      </header>

      <section className="profile-section">
        <h2 className="profile-title">Мои доски</h2>
        {!boardsReady && <p className="py-8 text-center text-sm text-muted">Загрузка…</p>}
        {boardsReady && boards.length === 0 && (
          <div className="profile-empty mt-4">
            <EmptyIllustration name="board" size="sm" />
            <p className="mt-2 text-muted">
              Досок пока нет.{" "}
              <Link href="/boards" className="font-semibold text-accent-strong hover:underline">
                Создать первую
              </Link>
            </p>
          </div>
        )}
        {boardsReady && boards.length > 0 && (
          <ul className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {boards.map((board) => {
              const count = boardPinCount(board);
              return (
                <li key={board.id}>
                  <Link href={`/board/${board.id}`} className="profile-board-card">
                    <p className="flex items-center gap-2 truncate font-semibold">
                      {board.title}
                      {board.isSecret && <IconLock size={13} className="shrink-0 text-muted" />}
                    </p>
                    {count === 0 ? (
                      <span className="profile-board-hint">Пока пусто · откройте, чтобы добавить</span>
                    ) : (
                      <span className="profile-count">{pinCountLabel(count)}</span>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="profile-section">
        <AuthorStats />
      </section>

      <section className="profile-section">
        <div className="flex items-center justify-between gap-4">
          <h2 className="profile-title">
            Мои пины{" "}
            {ownPins.some((p) => p.status && p.status !== "published") && (
              <span className="ml-1 align-middle text-xs font-semibold text-muted">
                · {ownPins.filter((p) => p.status && p.status !== "published").length} в обработке
              </span>
            )}
          </h2>
          {ownPins.length > 0 && (
            <Link href="/pin/new" className="profile-btn profile-btn-primary profile-btn-sm">
              <IconPlus size={16} />
              Загрузить пин
            </Link>
          )}
        </div>
        {ownPins.length === 0 ? (
          <div className="profile-empty mt-4">
            <EmptyIllustration name="box" size="sm" className="profile-empty-art" />
            <p className="mt-2 text-muted">Своих пинов пока нет — загрузите первую картинку.</p>
            <Link href="/pin/new" className="profile-btn profile-btn-primary profile-btn-sm mt-4">
              <IconPlus size={16} />
              Загрузить первый пин
            </Link>
          </div>
        ) : (
          <div className="mt-4">
            <MasonryGrid pins={ownPins} />
          </div>
        )}
      </section>

    </div>
    <PhysicsPile />
    </>
  );
}
