"use client";

// Детальный просмотр пина: картинка, автор, один ряд действий, заголовок,
// описание, строка метаданных, реакции. Ниже — комментарии и «Похожие идеи».
//
// Порядок на мобильном продиктован экраном 375–390 px: сначала работа
// (картинка от края до края, без подложки и полей), затем то, что с ней можно
// сделать, и только потом текст. Главное действие «Сохранить» стоит первым
// в правом кластере и не уезжает под сгиб; при нехватке ширины кластер
// переносится на вторую строку сам (flex-wrap), а не сжимает кнопки.
//
// Метаданные живут одной строкой одного размера и цвета: категория, число
// сохранений и лицензия. Раньше это были плашка, отдельный текст и чип
// в обводке — три разных веса для данных одного порядка.

import Link from "next/link";
import { useEffect, useState } from "react";
import { pinDisplayDescription, pinDisplayTitle, pinImageSize, pinSlides, type Pin } from "@/lib/pin";
import { categoryHref } from "@/lib/categories";
import { countLabel } from "@/lib/plural";
import { track } from "@/lib/track";
import { apiFollow, apiPublicUser, apiUnfollow } from "@/lib/api/social";
import { MediaCarousel } from "@/components/ui/MediaCarousel";
import { Avatar } from "@/components/ui/Avatar";
import { Comments } from "@/components/pin/Comments";
import { MasonryGrid } from "@/components/ui/MasonryGrid";
import { OwnerControls } from "@/components/pin/OwnerControls";
import { ACTION_BUTTON, PinActions } from "@/components/pin/PinActions";
import { ReactionBar } from "@/components/pin/ReactionBar";
import { SaversRow } from "@/components/pin/SaversRow";
import { PinProcessingProgress } from "@/components/pin/PinProcessingProgress";
import { ReportButton } from "@/components/report/ReportButton";
import { SaveControls } from "@/components/pin/SaveControls";
import { IconArrowLeft, IconComment, IconHeart, IconMore } from "@/components/ui/Icons";
import { useLikes } from "@/lib/state/likes";
import { useUser } from "@/lib/state/session";

// Иконка со счётчиком: число не отдельная кнопка и не подпись под иконкой,
// а часть той же кнопки — иначе счётчик выглядит ссылкой рядом с действием.
const ICON_WITH_COUNT =
  "flex h-11 shrink-0 items-center justify-center gap-1 rounded-full px-2.5 transition-colors active:scale-95";

// Лицензия в коротком виде: «by-sa 2.0» → «CC BY-SA 2.0».
function licenseLabel(license: string): string {
  const clean = license.trim();
  return /^cc\b/i.test(clean) ? clean.toUpperCase().replace(/^CC\s*/i, "CC ") : `CC ${clean}`;
}

function sourceLabel(pin: Pin): string {
  if (pin.provider) return pin.provider;
  if (!pin.pageUrl) return "не указан";
  try {
    return new URL(pin.pageUrl).hostname.replace(/^www\./, "") || "не указан";
  } catch {
    return "не указан";
  }
}

// Кликабельный лайк: контур → залитое сердце. Число живёт с того же места.
function LikeButton({ pinId, baseLikes }: { pinId: string; baseLikes: number }) {
  const { isLiked, toggle } = useLikes();
  const liked = isLiked(pinId);
  // baseLikes — серверный COUNT(*) по всем лайкам, лайк зрителя в нём уже
  // учтён. Прежний «+1 за liked» показывал у лайкнутого пина лишнюю единицу,
  // а после снятия лайка — тоже единицу сверху. Серверное число честнее;
  // счётчик догонит приливку при следующем рендере, как в карточках ленты.
  const shown = baseLikes;

  return (
    <button
      type="button"
      onClick={() => toggle(pinId)}
      aria-pressed={liked}
      title={liked ? "Убрать лайк" : "Поставить лайк"}
      aria-label={
        `${liked ? "Убрать лайк" : "Поставить лайк"}` + (shown > 0 ? `, сейчас ${shown}` : "")
      }
      className={`${ICON_WITH_COUNT} ${
        liked
          ? "text-danger hover:bg-danger/10"
          : "text-muted hover:bg-surface hover:text-foreground"
      }`}
    >
      <IconHeart size={22} filled={liked} />
      {shown > 0 && (
        <span className="text-xs font-semibold tabular-nums">{shown}</span>
      )}
    </button>
  );
}

// Палец ведёт к комментариям, а не открывает пустую страницу: на мобильном
// это самый ожидаемый переход из ряда действий. Счётчик отдаёт сам блок
// комментариев через onCount — второй запрос за тем же числом не нужен.
function CommentsButton({ count }: { count: number }) {
  return (
    <button
      type="button"
      aria-label={count > 0 ? `Комментарии, ${count}` : "Комментарии"}
      title="Комментарии"
      onClick={() => {
        document.getElementById("comments")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }}
      className={`${ICON_WITH_COUNT} text-muted hover:bg-surface hover:text-foreground`}
    >
      <IconComment size={22} />
      {count > 0 && <span className="text-xs font-semibold tabular-nums">{count}</span>}
    </button>
  );
}

// Автор: кто и откуда. Подписка — вторичная кнопка в обводке, потому что
// главное действие страницы — «Сохранить», и два залитых акцента рядом
// отнимали бы друг у друга вес. Состояние подписки спрашиваем только у
// вошедшего и только когда у пина есть аккаунт автора.
function AuthorBlock({ pin }: { pin: Pin }) {
  const { user, ready } = useUser();
  const isSelf = Boolean(pin.userId) && pin.userId === user?.id;
  const [following, setFollowing] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!ready || !user || !pin.userId || isSelf) return;
    const controller = new AbortController();
    apiPublicUser(pin.userId, controller.signal)
      .then((data) => {
        if (data) setFollowing(data.isFollowing);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [ready, user, pin.userId, isSelf]);

  const toggleFollow = async () => {
    if (!pin.userId || busy) return;
    const next = !following;
    setFollowing(next);
    setBusy(true);
    try {
      if (next) await apiFollow(pin.userId);
      else await apiUnfollow(pin.userId);
    } catch {
      setFollowing(!next); // откат: кнопка не врёт о состоянии
    } finally {
      setBusy(false);
    }
  };

  const name = (
    <p className="truncate text-sm font-semibold leading-tight">{pin.author}</p>
  );
  const source = pin.pageUrl ? (
    <a
      href={pin.pageUrl}
      target="_blank"
      rel="noopener noreferrer"
      className="block truncate text-xs text-muted underline-offset-2 hover:text-foreground hover:underline"
    >
      источник: {sourceLabel(pin)}
    </a>
  ) : (
    <p className="truncate text-xs text-muted">
      {pin.userId ? "профиль автора" : "автор пина"}
    </p>
  );

  return (
    <div className="flex min-w-0 items-center gap-3">
      <Avatar name={pin.author} url={pin.authorAvatar ?? null} size={36} textSize="text-sm" />
      <div className="min-w-0 flex-1">
        {pin.userId ? (
          <Link href={`/profile/${pin.userId}`} className="block min-h-10 py-0.5 hover:opacity-90">
            {name}
            {source}
          </Link>
        ) : (
          <>
            {name}
            {source}
          </>
        )}
      </div>
      {pin.userId && !isSelf && following !== null && (
        <button
          type="button"
          onClick={toggleFollow}
          aria-pressed={following}
          className={`shrink-0 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
            following
              ? "min-h-9 border-border bg-surface text-muted hover:text-foreground"
              : "min-h-9 border-border-soft text-foreground hover:bg-surface"
          }`}
        >
          {following ? "Вы подписаны" : "Подписаться"}
        </button>
      )}
    </div>
  );
}

// Меню «…»: то, что не заслуживает места в ряду действий.
function MoreMenu({ pin }: { pin: Pin }) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Ещё"
        title="Ещё"
        className={ACTION_BUTTON}
      >
        <IconMore size={22} />
      </button>
      {open && (
        <>
          <button
            type="button"
            aria-label="Закрыть меню"
            className="fixed inset-0 z-40 cursor-default"
            onClick={() => setOpen(false)}
          />
          <div
            role="menu"
            aria-label="Действия с пином"
            className="animate-pop absolute right-0 top-12 z-50 w-60 rounded-2xl bg-background p-2 shadow-overlay ring-1 ring-border-soft"
          >
            <ReportButton pin={pin.id} variant="menuitem" onDone={() => setOpen(false)} />
          </div>
        </>
      )}
    </div>
  );
}

export function PinDetail({ pin, related }: { pin: Pin; related: Pin[] }) {
  const { user, ready } = useUser();
  const ownPin = Boolean(pin.userId) && pin.userId === user?.id;
  const [commentCount, setCommentCount] = useState(0);
  // Автоперевод показываем вместо оригинала, но человек всегда может вернуть
  // оригинальный текст: он остаётся в title/description.
  const [showOriginal, setShowOriginal] = useState(false);
  const hasTranslation = Boolean(pin.titleTranslated || pin.descriptionTranslated);
  const shownTitle = showOriginal ? pin.title : pinDisplayTitle(pin);
  const shownDescription = showOriginal ? pin.description : pinDisplayDescription(pin);
  // Показ страницы пина — главный вход с поиска и из мессенджеров. Без него
  // индексируемые страницы оставались единственными, о которых ничего не известно.
  useEffect(() => {
    // неопубликованный пин — не показ: счётчик вида ему до публикации не нужен
    if (!pin.status || pin.status === "published") track.pinView(pin.id);
  }, [pin.id, pin.status]);

  // Страница ещё не опубликованного своего пина — трекер обработки вместо
  // обычного пина: публичной части у него пока нет.
  if (pin.status && pin.status !== "published") {
    return <PinProcessingProgress pin={pin} />;
  }

  return (
    // pb-24 на мобильном — место под нижнюю панель: текст описания больше
    // не уезжает под неё. На см+ панели нет, отступ убирается.
    <div className="mx-auto w-full max-w-shell pb-24 sm:px-4 sm:pb-0">
      <Link
        href="/"
        className="mx-4 mt-4 inline-flex min-h-11 items-center gap-2 rounded-full px-3 text-sm font-semibold text-muted hover:bg-surface sm:mx-0 sm:px-4"
      >
        <IconArrowLeft size={16} />В ленту
      </Link>

      {/* relative z-30 — карточка выше сезонного снега (он на z-20): декор не должен
          ложиться частицами поверх текста и кнопок. */}
      <section className="relative z-30 mt-2 grid gap-0 sm:mt-4 sm:gap-8 sm:rounded-3xl sm:border sm:border-border-soft sm:bg-surface-card sm:p-6 sm:shadow-card md:grid-cols-2">
        {/* Работа от края до края: на мобильном без полей карточки и без
            скруглений — экран не тратится на рамки вокруг картинки. */}
        <div className="w-full md:m-auto">
          <MediaCarousel
            slides={pinSlides(pin)}
            alt={pin.alt || shownTitle}
            cover={pinImageSize(pin)}
            variant="detail"
            preload
            rounded="rounded-none sm:rounded-2xl"
            sizes="(max-width: 640px) 100vw, (max-width: 768px) 92vw, 45vw"
            onSlideView={() => track.slideView(pin.id)}
          />
        </div>

        <div className="flex flex-col px-4 pt-3 sm:px-0 sm:py-2">
          <AuthorBlock pin={pin} />

          {/* Слева — работа, справа — куда сохранить и «Сохранить». Кластер
              переносится на вторую строку сам, если ширина не позволяет. */}
          <div className="mt-3 flex flex-wrap items-center gap-y-2">
            <div className="-ml-2.5 flex items-center">
              <LikeButton pinId={pin.id} baseLikes={pin.likes} />
              <CommentsButton count={commentCount} />
              <PinActions pin={pin} />
            </div>
            <div className="ml-auto flex items-center gap-1">
              <SaveControls pin={pin} size="mini" />
              {ready && !ownPin ? <MoreMenu pin={pin} /> : null}
            </div>
          </div>

          <h1 className="mt-3 text-2xl font-extrabold leading-snug sm:mt-4 sm:text-3xl">
            {shownTitle}
          </h1>
          {shownDescription && (
            <p className="mt-2.5 leading-relaxed text-foreground">{shownDescription}</p>
          )}
          {hasTranslation && (
            <p className="mt-2 flex flex-wrap items-center gap-x-2 text-[13px] text-muted">
              <span>{showOriginal ? "Оригинальный текст" : "Переведено автоматически"}</span>
              <button
                type="button"
                onClick={() => setShowOriginal((value) => !value)}
                className="min-h-9 font-medium underline underline-offset-2 hover:text-foreground"
              >
                {showOriginal ? "Показать перевод" : "Показать оригинал"}
              </button>
            </p>
          )}

          {/* Одна строка метаданных: одинаковый размер, цвет и отступы. */}
          <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
            <Link
              href={categoryHref(pin.category)}
              className="inline-flex min-h-10 items-center font-medium underline-offset-2 hover:text-foreground hover:underline"
            >
              {pin.category}
            </Link>
            {typeof pin.saves === "number" && pin.saves > 0 && (
              <>
                <span aria-hidden="true">·</span>
                <span>{countLabel(pin.saves, "сохранение", "сохранения", "сохранений")}</span>
              </>
            )}
            {pin.license && (
              <>
                <span aria-hidden="true">·</span>
                {pin.licenseUrl || pin.pageUrl ? (
                  <a
                    href={pin.licenseUrl ?? pin.pageUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline-offset-2 hover:text-foreground hover:underline"
                  >
                    {licenseLabel(pin.license)}
                  </a>
                ) : (
                  <span>{licenseLabel(pin.license)}</span>
                )}
              </>
            )}
          </p>

          <ul className="mt-3 flex flex-wrap gap-2">
            {pin.tags.map((tag) => (
              <li key={tag}>
                <Link
                  href={`/tag/${encodeURIComponent(tag)}`}
                  className="flex min-h-10 items-center rounded-full bg-surface px-3 text-xs text-muted transition-colors hover:text-foreground"
                >
                  #{tag}
                </Link>
              </li>
            ))}
          </ul>

          <SaversRow pinId={pin.id} />

          {/* Реакции — отклик на прочитанное, поэтому после заголовка и описания. */}
          <ReactionBar pinId={pin.id} />

          {ownPin && (
            <div className="mt-4 flex items-end gap-3">
              <div className="min-w-0 flex-1">
                <OwnerControls pin={pin} />
              </div>
            </div>
          )}
        </div>
      </section>

      <div id="comments" className="relative z-30 px-4 sm:px-0">
        <Comments pinId={pin.id} pinOwnerId={pin.userId} onCount={setCommentCount} />
      </div>

      {related.length > 0 && (
        <section className="relative z-30 mt-10 border-t border-border-soft px-4 pt-8 sm:px-0">
          <h2 className="mb-4 text-lg font-bold">Похожие идеи</h2>
          <MasonryGrid pins={related} variant="related" />
        </section>
      )}
    </div>
  );
}
