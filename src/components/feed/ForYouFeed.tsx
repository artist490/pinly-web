"use client";

// Вкладка «По вашим интересам»: персональная подборка пинов (сервер строит её
// по вкусу и истории поиска) и рекомендации авторов/досок.

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFollow, apiUnfollow } from "@/lib/api/social";
import {
  apiRecommendations,
  type RecommendedAuthor,
  type RecommendedBoard,
} from "@/lib/api/social-ext";
import { countLabel, pinCountLabel } from "@/lib/plural";
import { Avatar } from "@/components/ui/Avatar";
import { InfiniteFeed } from "@/components/feed/InfiniteFeed";
import { useToast } from "@/components/ui/Toast";

export function ForYouFeed() {
  const { show } = useToast();
  const [authors, setAuthors] = useState<RecommendedAuthor[]>([]);
  const [boards, setBoards] = useState<RecommendedBoard[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    apiRecommendations(controller.signal)
      .then((rec) => {
        if (cancelled) return;
        setAuthors(rec.authors);
        setBoards(rec.boards);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  const toggleFollow = async (author: RecommendedAuthor) => {
    if (busy) return;
    setBusy(author.id);
    try {
      if (author.isFollowing) await apiUnfollow(author.id);
      else await apiFollow(author.id);
      const rec = await apiRecommendations();
      setAuthors(rec.authors);
      setBoards(rec.boards);
    } catch {
      show(author.isFollowing ? "Отписаться не вышло." : "Подписка не оформилась — попробуйте ещё раз.");
    } finally {
      setBusy(null);
    }
  };

  const hasRecommendations = authors.length > 0 || boards.length > 0;

  return (
    <div>
      {hasRecommendations && (
        <section className="mb-8">
          <h2 className="mb-3 text-lg font-bold">Вам может понравиться</h2>
          {authors.length > 0 && (
            <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {authors.map((author) => (
                <li key={author.id} className="flex items-center gap-3 rounded-2xl bg-surface-card p-4">
                  <Avatar name={author.name} url={author.avatarUrl} size={44} />
                  <div className="min-w-0 flex-1">
                    <Link
                      href={`/profile/${encodeURIComponent(author.id)}`}
                      className="block truncate font-semibold hover:underline"
                    >
                      {author.name}
                    </Link>
                    <p className="text-xs text-muted">
                      {pinCountLabel(author.pinsCount)} ·{" "}
                      {countLabel(author.followers, "подписчик", "подписчика", "подписчиков")}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void toggleFollow(author)}
                    disabled={busy === author.id}
                    aria-pressed={author.isFollowing}
                    className={`shrink-0 rounded-full px-3 py-1.5 text-sm font-semibold disabled:opacity-50 ${
                      author.isFollowing
                        ? "border border-border-soft text-muted hover:bg-surface-hover"
                        : "bg-foreground text-background hover:opacity-90"
                    }`}
                  >
                    {author.isFollowing ? "Вы подписаны" : "Подписаться"}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {boards.length > 0 && (
            <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
              {boards.map((board) => (
                <li key={board.id}>
                  <Link
                    href={`/board/${encodeURIComponent(board.id)}`}
                    className="block rounded-2xl bg-surface-card p-4 hover:bg-surface-hover"
                  >
                    <p className="truncate font-semibold">{board.title}</p>
                    <p className="text-xs text-muted">
                      {pinCountLabel(board.pinsCount)} · {board.owner.name}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {/* Персональную подборку отдаёт /api/feed: при cookie сессии первые
          ~80% страницы строятся по вектору вкуса и истории поиска. */}
      <InfiniteFeed />
    </div>
  );
}
