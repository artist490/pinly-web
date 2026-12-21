"use client";

// Комментарии к пину: список с ответами (один уровень вложенности, как
// у Пинтереста), лайки комментариев, форма для вошедших, удаление своего
// (любого — если пин ваш).

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  apiAddComment,
  apiComments,
  apiDeleteComment,
  apiLikeComment,
  apiMentionSuggest,
  apiUnlikeComment,
  type Comment,
  type MentionSuggestion,
} from "@/lib/api/social";
import { useUser } from "@/lib/state/session";
import { ApiError } from "@/lib/api/http";
import { countLabel } from "@/lib/plural";
import { timeAgo } from "@/lib/time";
import { Avatar } from "@/components/ui/Avatar";
import { IconHeart, IconSend, IconTrash } from "@/components/ui/Icons";

// Текст комментария с кликабельными @упоминаниями: токен ищем среди
// упомянутых бэкендом пользователей по полному имени или его первому слову.
const MENTION_RE = /(@[A-Za-zА-Яа-яЁё0-9_]+)/g;

// @токен, который поймёт бэкенд: первое слово имени без знаков вне [\w]
// («Анна-Мария» → «АннаМария», «Анна Мария» → «Анна»).
function mentionToken(name: string): string {
  const first = name.trim().split(/\s+/)[0] ?? "";
  return (
    first.replace(/[^A-Za-zА-Яа-яЁё0-9_]/g, "") ||
    name.replace(/[^A-Za-zА-Яа-яЁё0-9_]/g, "")
  );
}

// Активное упоминание прямо перед курсором: «@» в начале строки или после
// пробела, дальше до 30 символов имени.
function activeMention(value: string, caret: number): { start: number; query: string } | null {
  const before = value.slice(0, caret);
  const m = before.match(/(?:^|\s)@([A-Za-zА-Яа-яЁё0-9_]{0,30})$/);
  if (!m) return null;
  const query = m[1] ?? "";
  return { start: caret - query.length - 1, query };
}

function CommentText({ comment }: { comment: Comment }) {
  const mentions = comment.mentions ?? [];
  const resolve = (token: string) => {
    const query = token.slice(1).toLowerCase();
    return mentions.find((m) => {
      const name = m.name.toLowerCase();
      return name === query || name.split(/\s+/)[0] === query;
    });
  };
  return (
    <p className="mt-1 text-sm break-words">
      {comment.text.split(MENTION_RE).map((part, i) => {
        if (!part.startsWith("@")) return part;
        const m = resolve(part);
        return m ? (
          <Link
            key={i}
            href={`/profile/${m.id}`}
            className="font-semibold text-accent-strong hover:underline"
          >
            {part}
          </Link>
        ) : (
          part
        );
      })}
    </p>
  );
}

function CommentStats({ comment }: { comment: Comment }) {
  return (
    <>
      <span className="ml-2 text-xs text-muted">{timeAgo(comment.createdAt)}</span>
      {comment.likes > 0 && (
        <span className="ml-2 text-xs text-muted">
          {countLabel(comment.likes, "лайк", "лайка", "лайков")}
        </span>
      )}
    </>
  );
}

function CommentActions({
  comment,
  canDelete,
  busy,
  onReply,
  onToggleLike,
  onRemove,
}: {
  comment: Comment;
  canDelete: boolean;
  busy: boolean;
  onReply: () => void;
  onToggleLike: () => void;
  onRemove: () => void;
}) {
  const { user } = useUser();
  const liked = comment.likedByMe;
  return (
    <div className="mt-1 flex items-center gap-1 text-xs">
      <button
        type="button"
        onClick={onReply}
        className="rounded-full px-2 py-1 font-semibold text-muted hover:bg-surface-hover hover:text-foreground"
      >
        Ответить
      </button>
      {user ? (
        <button
          type="button"
          onClick={onToggleLike}
          disabled={busy}
          aria-pressed={liked}
          aria-label={liked ? "Убрать лайк" : "Поставить лайк"}
          className={`flex min-h-8 items-center gap-1 rounded-full px-2 py-1 transition-colors ${
            liked ? "text-accent-strong" : "text-muted hover:bg-surface-hover"
          }`}
        >
          <IconHeart size={12} filled={liked} />
          {comment.likes > 0 && <span>{comment.likes}</span>}
        </button>
      ) : (
        <Link
          href="/login"
          aria-label="Войдите, чтобы поставить лайк"
          className="flex min-h-8 items-center gap-1 rounded-full px-2 py-1 text-muted hover:bg-surface-hover"
        >
          <IconHeart size={12} />
          {comment.likes > 0 && <span>{comment.likes}</span>}
        </Link>
      )}
      {canDelete && (
        <button
          type="button"
          onClick={onRemove}
          disabled={busy}
          aria-label="Удалить комментарий"
          className="grid h-8 w-8 place-items-center rounded-full text-muted hover:bg-surface-hover hover:text-danger disabled:opacity-50"
        >
          <IconTrash size={12} />
        </button>
      )}
    </div>
  );
}

function CommentItem({
  comment,
  pinOwnerId,
  busy,
  onReply,
  onRemove,
  onToggleLike,
}: {
  comment: Comment;
  pinOwnerId?: string;
  busy: boolean;
  onReply: (comment: Comment) => void;
  onRemove: (commentId: string) => void;
  onToggleLike: (comment: Comment) => void;
}) {
  const { user } = useUser();
  const canDelete = (c: Comment) =>
    !!user && (c.author.id === user.id || user.id === pinOwnerId);

  return (
    <li className="flex gap-3">
      <Avatar name={comment.author.name} url={comment.author.avatarUrl} size={36} />
      <div className="min-w-0 flex-1">
        <p className="text-sm">
          <Link
            href={`/profile/${comment.author.id}`}
            className="font-semibold hover:text-accent-strong"
          >
            {comment.author.name}
          </Link>
          <CommentStats comment={comment} />
        </p>
        <CommentText comment={comment} />
        <CommentActions
          comment={comment}
          canDelete={canDelete(comment)}
          busy={busy}
          onReply={() => onReply(comment)}
          onToggleLike={() => onToggleLike(comment)}
          onRemove={() => onRemove(comment.id)}
        />
        {comment.replies.length > 0 && (
          <ul className="mt-3 space-y-3 border-l-2 border-border-soft pl-3">
            {comment.replies.map((reply) => (
              <li key={reply.id} className="flex gap-2">
                <Avatar name={reply.author.name} url={reply.author.avatarUrl} size={28} />
                <div className="min-w-0 flex-1">
                  <p className="text-sm">
                    <Link
                      href={`/profile/${reply.author.id}`}
                      className="font-semibold hover:text-accent-strong"
                    >
                      {reply.author.name}
                    </Link>
                    <CommentStats comment={reply} />
                  </p>
                  <CommentText comment={reply} />
                  <CommentActions
                    comment={reply}
                    canDelete={canDelete(reply)}
                    busy={busy}
                    onReply={() => onReply(comment)}
                    onToggleLike={() => onToggleLike(reply)}
                    onRemove={() => onRemove(reply.id)}
                  />
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  );
}

export function Comments({
  pinId,
  pinOwnerId,
  onCount,
}: {
  pinId: string;
  pinOwnerId?: string;
  // Число комментариев нужно ряду действий на странице пина: счётчик живёт там,
  // а список — здесь, поэтому отдаём его наружу вместо второго запроса.
  onCount?: (n: number) => void;
}) {
  const { user, enabled } = useUser();
  const [items, setItems] = useState<Comment[]>([]);
  const [text, setText] = useState("");
  const [replyTo, setReplyTo] = useState<{ id: string; authorId: string; name: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  // Тик перерисовки: относительное время «N минут назад» не должно застывать.
  const [, setTick] = useState(0);
  // Автодополнение @упоминаний в поле комментария.
  const [mention, setMention] = useState<{ start: number; query: string } | null>(null);
  const [suggestions, setSuggestions] = useState<MentionSuggestion[]>([]);
  const [mentionIndex, setMentionIndex] = useState(0);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const reload = useCallback(async () => {
    try {
      setItems(await apiComments(pinId));
    } catch {
      // бэкенд аккаунтов недоступен — комментариев не показываем
    }
  }, [pinId]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    apiComments(pinId, controller.signal)
      .then((list) => {
        if (!cancelled) setItems(list);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setLoaded(true);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [pinId]);

  // Живой поток комментариев пина: сервер будит вкладку при добавлении,
  // удалении и лайках, и список перечитывается без перезагрузки страницы.
  // Если EventSource недоступен или оборвался, работает запасной опрос;
  // при возврате на вкладку данные обновляются сразу.
  useEffect(() => {
    if (!enabled) return;
    let closed = false;
    let poll: ReturnType<typeof setInterval> | null = null;
    let source: EventSource | null = null;

    const refresh = () => {
      if (closed || document.visibilityState === "hidden") return;
      void reload();
    };
    const startPolling = () => {
      if (poll === null) poll = setInterval(refresh, 15000);
    };
    const stopPolling = () => {
      if (poll !== null) {
        clearInterval(poll);
        poll = null;
      }
    };

    if (typeof EventSource !== "undefined") {
      source = new EventSource(
        `/api/pin/${encodeURIComponent(pinId)}/comments/live`,
      );
      source.onmessage = (event: MessageEvent<string>) => {
        try {
          const payload = JSON.parse(event.data) as { kind?: string };
          if (payload.kind === "comments" || payload.kind === "ready") refresh();
        } catch {
          // битая строка от прокси — не повод ронять страницу
        }
      };
      source.onopen = stopPolling;
      source.onerror = startPolling;
    } else {
      startPolling();
    }

    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);

    const tick = setInterval(() => {
      if (document.visibilityState !== "hidden") setTick((n) => n + 1);
    }, 30000);

    return () => {
      closed = true;
      stopPolling();
      source?.close();
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
      clearInterval(tick);
    };
  }, [enabled, pinId, reload]);

  const countAll = items.reduce((sum, c) => sum + 1 + c.replies.length, 0);
  useEffect(() => {
    if (loaded) onCount?.(countAll);
  }, [countAll, loaded, onCount]);

  // Подсказки пользователей для набранного @запроса: с задержкой и отменой,
  // чтобы каждый символ не дёргал бэкенд.
  useEffect(() => {
    const query = mention?.query ?? "";
    if (!user || query.length < 1) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      apiMentionSuggest(query, controller.signal)
        .then((users) => {
          setSuggestions(users);
          setMentionIndex(0);
        })
        .catch(() => undefined);
    }, 150);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [mention?.query, user]);

  const pickMention = (suggestion: MentionSuggestion) => {
    if (!mention) return;
    const token = `@${mentionToken(suggestion.name)} `;
    const caret = mention.start + 1 + mention.query.length;
    const next = text.slice(0, mention.start) + token + text.slice(caret);
    setText(next);
    setMention(null);
    setSuggestions([]);
    setMentionIndex(0);
    const pos = mention.start + token.length;
    requestAnimationFrame(() => {
      const el = textareaRef.current;
      if (el) {
        el.focus();
        el.setSelectionRange(pos, pos);
      }
    });
  };

  if (!enabled || !loaded) return null;

  const post = async () => {
    const clean = text.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiAddComment(pinId, clean, replyTo?.id);
      setText("");
      setReplyTo(null);
      setMention(null);
      setSuggestions([]);
      await reload();
    } catch (err) {
      // Отказ модерации приходит осмысленным текстом (мат/спам/фишинг) —
      // показываем его, а не общую фразу «не удалось отправить».
      setError(
        err instanceof ApiError && err.serverMessage
          ? err.serverMessage
          : "Не удалось отправить комментарий.",
      );
    } finally {
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    post();
  };

  const remove = async (commentId: string) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiDeleteComment(commentId);
      await reload();
    } catch {
      setError("Не удалось удалить комментарий.");
    } finally {
      setBusy(false);
    }
  };

  // Оптимистичный тоггл: счётчик и флаг меняются сразу, ответ сервера
  // (актуальный счётчик) подтверждает или исправляет состояние.
  const toggleLike = async (comment: Comment) => {
    if (busy) return;
    const apply = (list: Comment[]): Comment[] =>
      list.map((c) => {
        const patch = (item: Comment): Comment =>
          item.id === comment.id
            ? {
                ...item,
                likedByMe: !item.likedByMe,
                likes: Math.max(0, item.likes + (item.likedByMe ? -1 : 1)),
              }
            : { ...item, replies: item.replies.map(patch) };
        return patch(c);
      });
    setItems(apply);
    try {
      const likes = comment.likedByMe
        ? await apiUnlikeComment(comment.id)
        : await apiLikeComment(comment.id);
      setItems((list) =>
        list.map((c) => {
          const sync = (item: Comment): Comment =>
            item.id === comment.id
              ? { ...item, likes }
              : { ...item, replies: item.replies.map(sync) };
          return sync(c);
        }),
      );
    } catch {
      setItems(apply); // откат оптимистичного обновления
      setError("Не удалось поставить лайк.");
    }
  };

  const startReply = (comment: Comment) => {
    // id — это id комментария: он уходит в apiAddComment как parentId.
    // Ссылка «Ответ <имя>» ведёт на профиль автора, поэтому нужен и authorId.
    setReplyTo({ id: comment.id, authorId: comment.author.id, name: comment.author.name });
  };

  const viewerName = user?.displayName ?? "Я";

  return (
    <section className="mt-8">
      <h2 className="text-lg font-bold">
        {countAll > 0
          ? countLabel(countAll, "комментарий", "комментария", "комментариев")
          : "Комментарии"}
      </h2>

      {items.length === 0 && (
        <p className="mt-3 rounded-2xl bg-surface/60 px-4 py-5 text-sm text-muted">
          Пока нет комментариев — будьте первым.
        </p>
      )}

      <ul className="mt-4 space-y-4">
        {items.map((comment) => (
          <CommentItem
            key={comment.id}
            comment={comment}
            pinOwnerId={pinOwnerId}
            busy={busy}
            onReply={startReply}
            onRemove={remove}
            onToggleLike={toggleLike}
          />
        ))}
      </ul>

      {user ? (
        <form onSubmit={submit} className="mt-5 flex gap-3">
          <Avatar name={viewerName} url={user.avatarUrl} size={36} />
          <div className="min-w-0 flex-1">
            {replyTo && (
              <p className="mb-1 text-xs text-muted">
                Ответ{" "}
                <Link href={`/profile/${replyTo.authorId}`} className="font-semibold">
                  {replyTo.name}
                </Link>{" "}
                <button
                  type="button"
                  onClick={() => setReplyTo(null)}
                  className="ml-1 text-muted underline hover:text-foreground"
                >
                  отменить
                </button>
              </p>
            )}
            {/* Кнопка и подсказка живут в поле: отдельная строка кнопок
                отрывала действие от текста, а подсказка занимала ещё одну. */}
            <div className="relative">
              {suggestions.length > 0 && mention && (
                <ul
                  role="listbox"
                  aria-label="Подсказки упоминаний"
                  className="absolute bottom-full left-0 right-0 z-20 mb-1 max-h-56 overflow-y-auto rounded-2xl border border-border-soft bg-surface py-1 shadow-lg"
                >
                  {suggestions.map((s, i) => (
                    <li key={s.id} role="option" aria-selected={i === mentionIndex}>
                      <button
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => pickMention(s)}
                        className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-surface-hover ${
                          i === mentionIndex ? "bg-surface-hover" : ""
                        }`}
                      >
                        <Avatar name={s.name} url={s.avatarUrl} size={24} />
                        <span className="truncate">{s.name}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <textarea
                ref={textareaRef}
                value={text}
                onChange={(e) => {
                  const value = e.target.value;
                  setText(value);
                  const caret = e.target.selectionStart ?? value.length;
                  const active = activeMention(value, caret);
                  if (active && active.query.length > 0) {
                    setMention(active);
                    setMentionIndex(0);
                  } else {
                    setMention(null);
                    setSuggestions([]);
                  }
                }}
                onKeyDown={(e) => {
                  if (suggestions.length > 0) {
                    if (e.key === "ArrowDown") {
                      e.preventDefault();
                      setMentionIndex((i) => (i + 1) % suggestions.length);
                      return;
                    }
                    if (e.key === "ArrowUp") {
                      e.preventDefault();
                      setMentionIndex((i) => (i - 1 + suggestions.length) % suggestions.length);
                      return;
                    }
                    if (e.key === "Enter" || e.key === "Tab") {
                      e.preventDefault();
                      const picked = suggestions[mentionIndex] ?? suggestions[0];
                      if (picked) pickMention(picked);
                      return;
                    }
                    if (e.key === "Escape") {
                      e.preventDefault();
                      setMention(null);
                      setSuggestions([]);
                      return;
                    }
                  }
                  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) post();
                }}
                placeholder={replyTo ? `Ответить ${replyTo.name}…` : "Добавьте комментарий…"}
                aria-label={replyTo ? `Ответить ${replyTo.name}` : "Добавьте комментарий"}
                rows={2}
                maxLength={1000}
                className="w-full resize-none rounded-2xl bg-surface py-2.5 pl-3 pr-14 pb-8 text-sm outline-none placeholder:text-muted focus-visible:ring-2 focus-visible:ring-accent/60"
              />
              <span
                aria-hidden="true"
                className="pointer-events-none absolute bottom-2 left-3 text-[11px] text-muted"
              >
                Ctrl+Enter — отправить
              </span>
              <button
                type="submit"
                disabled={busy || !text.trim()}
                aria-label="Отправить"
                title="Отправить"
                className="absolute bottom-2 right-2 grid h-9 w-9 place-items-center rounded-full bg-accent-fill text-accent-on transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-strong focus-visible:ring-offset-2 focus-visible:ring-offset-background"
              >
                <IconSend size={16} />
              </button>
            </div>
            {error && (
              <p role="alert" className="mt-2 text-sm text-danger">
                {error}
              </p>
            )}
          </div>
        </form>
      ) : (
        <p className="mt-5 text-sm text-muted">
          <Link href="/login" className="font-semibold text-accent-strong hover:underline">
            Войдите
          </Link>
          , чтобы оставить комментарий.
        </p>
      )}
    </section>
  );
}
