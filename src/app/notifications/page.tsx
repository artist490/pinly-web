"use client";

// Личные уведомления: лайки, сохранения в доску, подписки, комментарии.
// Индивидуальные по построению — список отдаёт бэкенд строго по сессии.
// Открытие страницы помечает всё прочитанным, а колокольчик в шапке гаснет
// сразу (announce). Список обновляется сам: пока страница открыта, новые
// события приходят опросом, без перезагрузки.

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiNotifications, apiNotificationsReadAll, type NotificationItem, type NotificationType } from "@/lib/api/notifications";
import { onLive } from "@/lib/live";
import { useUser } from "@/lib/state/session";
import { timeAgo } from "@/lib/time";
import { Avatar } from "@/components/ui/Avatar";
import { SignInGate } from "@/components/ui/SignInGate";
import { IconBell, IconCheck, IconComment, IconFlag, IconFolder, IconHeart, IconImage, IconUserPlus } from "@/components/ui/Icons";
import { EmptyIllustration } from "@/components/ui/EmptyIllustration";

// Текст действия — согласуется с мужским именем автора события по умолчанию,
// как в RU-интерфейсах Pinterest/VK; пол автора серверу неизвестен.
const ACTION: Record<NotificationType, string> = {
  like: "оценил ваш пин",
  save: "сохранил ваш пин",
  follow: "подписался на вас",
  comment: "прокомментировал ваш пин",
  inspired: "вдохновился вашим пином",
  useful: "отметил ваш пин как полезный",
  want: "хочет повторить ваш пин",
  mention: "упомянул вас в комментарии",
  reply: "ответил на ваш комментарий",
  comment_like: "оценил ваш комментарий",
  group_pin: "добавил пин в вашу группу",
  group_poster: "дал вам право публиковать в группе",
  board_post: "опубликовал новую подборку",
  board_invite: "пригласил вас в соавторы доски",
  // системные: рендерятся без имени актора (актор — сам владелец)
  pin_published: "Ваш пин опубликован",
  pin_rejected: "Пин отклонён модерацией",
};

// Как часто перечитывается список; шаг того же порядка, что у сообщений.
const POLL_MS = 15_000;

function TypeIcon({ type }: { type: NotificationType }) {
  const cls = "grid h-9 w-9 shrink-0 place-items-center rounded-full";
  const icon = { size: 16 } as const;
  switch (type) {
    case "like":
      return (
        <span className={`${cls} bg-surface text-danger`}>
          <IconHeart {...icon} />
        </span>
      );
    case "save":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconFolder {...icon} />
        </span>
      );
    case "follow":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconUserPlus {...icon} />
        </span>
      );
    case "comment":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconComment {...icon} />
        </span>
      );
    case "inspired":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconImage {...icon} />
        </span>
      );
    case "useful":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconCheck {...icon} />
        </span>
      );
    case "want":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconImage {...icon} />
        </span>
      );
    case "mention":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconComment {...icon} />
        </span>
      );
    case "reply":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconComment {...icon} />
        </span>
      );
    case "comment_like":
      return (
        <span className={`${cls} bg-surface text-danger`}>
          <IconHeart {...icon} />
        </span>
      );
    case "group_pin":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconFolder {...icon} />
        </span>
      );
    case "group_poster":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconUserPlus {...icon} />
        </span>
      );
    case "board_post":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconFolder {...icon} />
        </span>
      );
    case "board_invite":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconUserPlus {...icon} />
        </span>
      );
    case "pin_published":
      return (
        <span className={`${cls} bg-surface text-foreground`}>
          <IconCheck {...icon} />
        </span>
      );
    case "pin_rejected":
      return (
        <span className={`${cls} bg-surface text-danger`}>
          <IconFlag {...icon} />
        </span>
      );
  }
}

function Row({ item, unread }: { item: NotificationItem; unread: boolean }) {
  const href = item.board
    ? `/board/${item.board.id}`
    : item.pin
      ? `/pin/${item.pin.id}`
      : `/profile/${item.actor.id}`;
  const title = item.board?.title ?? item.pin?.title;
  return (
    <li>
      <Link
        href={href}
        className={`flex items-start gap-3 rounded-2xl p-3 ring-1 ring-border-soft transition-colors hover:bg-surface-hover ${
          unread ? "bg-surface" : "bg-background"
        }`}
      >
        <TypeIcon type={item.type} />
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 text-sm">
            {item.type === "pin_published" || item.type === "pin_rejected" ? (
              <span className="truncate font-semibold">{ACTION[item.type]}</span>
            ) : (
              <>
                <span className="shrink-0">
                  <Avatar
                    name={item.actor.name}
                    url={item.actor.avatarUrl}
                    size={22}
                    textSize="text-[11px]"
                  />
                </span>
                <span className="truncate font-semibold">{item.actor.name}</span>
                <span className="truncate text-muted">{ACTION[item.type]}</span>
              </>
            )}
          </p>
          {title && (
            <p className="mt-0.5 truncate text-sm text-muted">«{title}»</p>
          )}
          <p className="mt-1 text-xs text-muted">{timeAgo(item.createdAt)}</p>
        </div>
        {unread && (
          <span
            aria-label="непрочитано"
            className="mt-2 h-2 w-2 shrink-0 rounded-full bg-accent-strong"
          />
        )}
      </Link>
    </li>
  );
}

export default function NotificationsPage() {
  const { user, ready, enabled } = useUser();
  const [items, setItems] = useState<NotificationItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Непрочитанные помечаются точкой. Страница открыта — сервер сразу считает
  // всё прочитанным, поэтому точка живёт на клиенте: у события, пришедшего с
  // read=false, она остаётся, пока человек не уйдёт со страницы, а не
  // исчезает через один опрос.
  const [unreadIds, setUnreadIds] = useState<ReadonlySet<string>>(new Set());
  // Успешного ответа ещё не было: пока он не пришёл, сбой — это ошибка на
  // экране. Ref, а не состояние: эффект не должен перезапускаться из-за него
  // и повторять первый запрос.
  const answered = useRef(false);

  useEffect(() => {
  if (!ready || !enabled || !user) return;
  let alive = true;
  // Список живой: пока страница открыта, новые оценки и подписки
  // приходят сами. Фоновая вкладка опросы пропускает — при возврате догоняем.
  // Первая загрузка идёт всегда: страница, открытая в фоновой вкладке, не
  // должна встречать человека пустотой.
  const load = (poll = false) => {
    if (poll && document.hidden) return;
    apiNotifications()
      .then(async (data) => {
        if (!alive) return;
        setItems(data.items);
        answered.current = true;
        setError(null);
        const fresh = data.items.filter((item) => !item.read).map((item) => item.id);
        if (fresh.length > 0) {
          setUnreadIds((prev) => new Set([...prev, ...fresh]));
          await apiNotificationsReadAll().catch(() => undefined);
        }
      })
      .catch(() => {
        // после первого удачного ответа мигание бэкенда список не стирает
        if (alive && !answered.current) setError("Не удалось загрузить уведомления");
      });
  };
  load();
  const timer = setInterval(() => load(true), POLL_MS);
  const onVisible = () => {
    if (!document.hidden) load();
  };
  document.addEventListener("visibilitychange", onVisible);
  // Сервер прислал событие (лайк, подписка, комментарий) — перечитываем
  // сразу, а не на следующем тике. В отличие от опроса, событие приходит и в
  // фоновую вкладку, поэтому видимость здесь не проверяем: список должен
  // быть свежим к возврату человека.
  const offLive = onLive("notifications", () => load());
  return () => {
    alive = false;
    clearInterval(timer);
    offLive();
    document.removeEventListener("visibilitychange", onVisible);
  };
}, [ready, enabled, user]);

  if (!ready || !enabled) return null;

  if (!user) return <SignInGate title="Уведомления" hint="Войдите в аккаунт, чтобы видеть оценки, сохранения и подписки." />;

  return (
    <main className="mx-auto w-full max-w-shell-text px-4 py-6">
      <h1 className="flex items-center gap-2 py-2 text-2xl font-extrabold sm:text-3xl">
        <IconBell size={20} />
        Уведомления
      </h1>
      {error && (
        <p className="py-10 text-center text-sm text-danger" role="alert">
          {error}
        </p>
      )}
      {!error && items === null && (
        <p className="py-10 text-center text-sm text-muted">Загрузка…</p>
      )}
      {items !== null && items.length === 0 && (
        <div className="py-10 text-center">
          <EmptyIllustration name="chat" />
          <p className="mt-3 text-sm text-muted">
            Пока тихо. Публикуйте пины — лайки, сохранения и подписчики появятся здесь.
          </p>
        </div>
      )}
      {items !== null && items.length > 0 && (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <Row key={item.id} item={item} unread={unreadIds.has(item.id)} />
          ))}
        </ul>
      )}
    </main>
  );
}
