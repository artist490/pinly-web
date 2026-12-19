"use client";

// Вкладка «Подписки»: свежие пины и открытые доски тех, на кого подписан,
// плюс расширенный соцслой — подборки-посты, активность, челлендж недели
// и рекомендации авторов/досок.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { Pin } from "@/lib/pin";
import { type PublicBoard } from "@/lib/api/boards";
import { apiFollow, apiUnfollow } from "@/lib/api/social";
import {
  apiCurrentChallenge,
  apiRecommendations,
  apiSubscriptionsExt,
  type Challenge,
  type RecommendedAuthor,
  type RecommendedBoard,
  type SubscriptionActivity,
  type SubscriptionPost,
} from "@/lib/api/social-ext";
import { countLabel, pinCountLabel } from "@/lib/plural";
import { timeAgo } from "@/lib/time";
import { MasonryGrid } from "@/components/ui/MasonryGrid";
import { SkeletonGrid } from "@/components/ui/SkeletonGrid";
import { Avatar } from "@/components/ui/Avatar";
import { PublicBoardCard } from "@/components/board/PublicBoardCard";
import { EmptyIllustration } from "@/components/ui/EmptyIllustration";
import { useToast } from "@/components/ui/Toast";

function activityText(item: SubscriptionActivity): { phrase: string; href: string | null } {
  const pinTitle = item.pinTitle || "без названия";
  const boardTitle = item.boardTitle || "без названия";
  switch (item.kind) {
    case "pin":
      return {
        phrase: `новый пин «${pinTitle}»`,
        href: item.pinId ? `/pin/${encodeURIComponent(item.pinId)}` : null,
      };
    case "save":
      return {
        phrase: `сохранён пин «${pinTitle}» в доску «${boardTitle}»`,
        href: item.pinId
          ? `/pin/${encodeURIComponent(item.pinId)}`
          : item.boardId
            ? `/board/${encodeURIComponent(item.boardId)}`
            : null,
      };
    case "board_post":
      return {
        phrase: `опубликована подборка «${boardTitle}»`,
        href: item.boardId ? `/board/${encodeURIComponent(item.boardId)}` : null,
      };
    case "comment":
      return {
        phrase: `комментарий к пину «${pinTitle}»`,
        href: item.pinId ? `/pin/${encodeURIComponent(item.pinId)}` : null,
      };
    default:
      return { phrase: "", href: null };
  }
}

export function SubscriptionsFeed() {
  const { show } = useToast();
  const [pins, setPins] = useState<Pin[]>([]);
  const [boards, setBoards] = useState<PublicBoard[]>([]);
  const [posts, setPosts] = useState<SubscriptionPost[]>([]);
  const [activity, setActivity] = useState<SubscriptionActivity[]>([]);
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [authors, setAuthors] = useState<RecommendedAuthor[]>([]);
  const [recBoards, setRecBoards] = useState<RecommendedBoard[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [followBusy, setFollowBusy] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    Promise.all([
      apiSubscriptionsExt(controller.signal).catch(() => null),
      apiRecommendations(controller.signal).catch(() => ({ authors: [], boards: [] })),
      apiCurrentChallenge(controller.signal).catch(() => null),
    ])
      .then(([subs, rec, ch]) => {
        if (cancelled) return;
        if (subs) {
          setPins(subs.pins);
          setBoards(subs.boards);
          setPosts(subs.posts);
          setActivity(subs.activity);
        } else {
          setFailed(true);
        }
        setAuthors(rec.authors);
        setRecBoards(rec.boards);
        setChallenge(ch);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  const refreshRecommendations = useCallback(async () => {
    try {
      const rec = await apiRecommendations();
      setAuthors(rec.authors);
      setRecBoards(rec.boards);
    } catch {
      // Рекомендации — вспомогательный блок: тихо оставляем прежние данные.
    }
  }, []);

  const toggleFollow = async (author: RecommendedAuthor) => {
    if (followBusy) return;
    setFollowBusy(author.id);
    try {
      if (author.isFollowing) await apiUnfollow(author.id);
      else await apiFollow(author.id);
      await refreshRecommendations();
    } catch {
      show(author.isFollowing ? "Отписаться не вышло." : "Подписка не оформилась — попробуйте ещё раз.");
    } finally {
      setFollowBusy(null);
    }
  };

  // Пустой экран на время загрузки — это «сайт не работает». Скелетон сетки
  // показывает, что контент едет, и повторяет раскладку будущих карточек.
  if (loading) {
    return (
      <div className="py-2" aria-busy="true">
        <span className="sr-only" role="status">
          Загрузка подписок…
        </span>
        <SkeletonGrid count={10} />
      </div>
    );
  }

  const challengeVisible = Boolean(challenge && (challenge.title || challenge.pins.length > 0));
  const hasRecommendations = authors.length > 0 || recBoards.length > 0;
  const isEmpty =
    pins.length === 0 &&
    boards.length === 0 &&
    posts.length === 0 &&
    activity.length === 0 &&
    !hasRecommendations &&
    !(challenge && challenge.pins.length > 0);

  if (failed && isEmpty) {
    return (
      <div className="py-20 text-center">
        <EmptyIllustration name="board" />
        <p className="mx-auto mt-3 max-w-md text-muted">
          Здесь появятся пины и доски авторов, на которых вы подписаны. Подписка — на странице
          автора: откройте её по клику на имя под пином.
        </p>
        <Link
          href="/"
          className="mt-5 inline-block rounded-full bg-foreground px-5 py-2.5 text-sm font-semibold text-background hover:opacity-90"
        >
          Найти авторов в ленте
        </Link>
      </div>
    );
  }

  if (isEmpty) {
    return (
      <div className="py-20 text-center">
        <EmptyIllustration name="board" />
        <p className="mx-auto mt-3 max-w-md text-muted">
          Здесь появятся пины и доски авторов, на которых вы подписаны. Подписка — на странице
          автора: откройте её по клику на имя под пином.
        </p>
        <Link
          href="/"
          className="mt-5 inline-block rounded-full bg-foreground px-5 py-2.5 text-sm font-semibold text-background hover:opacity-90"
        >
          Найти авторов в ленте
        </Link>
      </div>
    );
  }

  return (
    <div className="py-2">
      {challengeVisible && challenge && (
        <section className="mb-10 rounded-2xl bg-surface-card p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                Челлендж недели
              </p>
              <h2 className="mt-1 text-lg font-bold">{challenge.title}</h2>
              {challenge.description && (
                <p className="mt-1 max-w-2xl text-sm text-muted">{challenge.description}</p>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="profile-chip">
                {countLabel(challenge.participants, "участник", "участника", "участников")}
              </span>
              <Link
                href={`/tag/${encodeURIComponent(challenge.tag)}`}
                className="rounded-full bg-foreground px-4 py-1.5 text-sm font-semibold text-background hover:opacity-90"
              >
                #{challenge.tag}
              </Link>
            </div>
          </div>
          {challenge.pins.length > 0 && (
            <div className="mt-4">
              <MasonryGrid pins={challenge.pins} />
            </div>
          )}
        </section>
      )}

      {posts.length > 0 && (
        <section className="mb-10">
          <h2 className="mb-4 text-lg font-bold">Подборки подписок</h2>
          <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {posts.map((post) => (
              <li key={post.id} className="rounded-2xl bg-surface-card p-4">
                <div className="mb-2 flex items-center gap-2">
                  <Avatar name={post.owner?.name} url={post.owner?.avatarUrl} size={28} />
                  <Link
                    href={`/profile/${encodeURIComponent(post.owner?.id ?? "")}`}
                    className="truncate text-sm font-semibold hover:underline"
                  >
                    {post.owner?.name || "Пользователь"}
                  </Link>
                </div>
                {post.postText && <p className="mb-3 text-sm text-muted">{post.postText}</p>}
                <ul>
                  <PublicBoardCard board={post} />
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}

      {activity.length > 0 && (
        <section className="mb-10">
          <h2 className="mb-4 text-lg font-bold">Активность подписок</h2>
          <ul className="divide-y divide-border-soft rounded-2xl bg-surface-card">
            {activity.map((item, index) => {
              const { phrase, href } = activityText(item);
              if (!phrase) return null;
              return (
                <li
                  key={`${item.actor.id}-${item.kind}-${item.at}-${index}`}
                  className="flex items-start gap-3 px-4 py-3 text-sm"
                >
                  <Avatar name={item.actor.name} url={item.actor.avatarUrl} size={32} />
                  <div className="min-w-0 flex-1">
                    <p className="break-words">
                      <Link
                        href={`/profile/${encodeURIComponent(item.actor.id)}`}
                        className="font-semibold hover:underline"
                      >
                        {item.actor.name}
                      </Link>{" "}
                      —{" "}
                      {href ? (
                        <Link href={href} className="hover:underline">
                          {phrase}
                        </Link>
                      ) : (
                        phrase
                      )}
                    </p>
                    <p className="mt-0.5 text-xs text-muted">{timeAgo(item.at)}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {boards.length > 0 && (
        <section>
          <h2 className="mb-4 text-lg font-bold">Доски подписок</h2>
          <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {boards.map((board) => (
              <PublicBoardCard key={board.id} board={board} />
            ))}
          </ul>
        </section>
      )}

      {pins.length > 0 && (
        <section className="mt-10">
          <h2 className="mb-4 text-lg font-bold">Новые пины</h2>
          <MasonryGrid pins={pins} />
        </section>
      )}

      {hasRecommendations && (
        <section className="mt-10">
          <h2 className="mb-4 text-lg font-bold">Вам может понравиться</h2>
          {authors.length > 0 && (
            <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {authors.map((author) => (
                <li
                  key={author.id}
                  className="flex items-center gap-3 rounded-2xl bg-surface-card p-4"
                >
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
                    disabled={followBusy === author.id}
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
          {recBoards.length > 0 && (
            <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
              {recBoards.map((board) => (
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
    </div>
  );
}
