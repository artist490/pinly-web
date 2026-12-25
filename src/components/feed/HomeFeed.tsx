"use client";

// Главная (клиентская часть): чипсы категорий + бесконечная лента
// либо вкладка «Подписки».

import { CategoryChips } from "@/components/ui/CategoryChips";
import { InfiniteFeed } from "@/components/feed/InfiniteFeed";
import { SubscriptionsFeed } from "@/components/feed/SubscriptionsFeed";
import { ForYouFeed } from "@/components/feed/ForYouFeed";
import type { Pin } from "@/lib/pin";
import { track } from "@/lib/track";
import { useEffect, type ReactNode } from "react";

export function HomeFeed({
  category,
  feed,
  initialPins,
  initialCursor,
  heading,
  intro,
  promo,
}: {
  category?: string;
  feed?: string;
  initialPins?: Pin[];
  initialCursor?: number | null;
  // Видимый заголовок нужен посадочной странице категории: без h1 страница
  // для поисковика — набор картинок. На главной он остаётся скрытым.
  heading?: string;
  intro?: string;
  /** Серверный блок над лентой (баннер приложения на главной). */
  promo?: ReactNode;
}) {
  const subscriptions = feed === "subscriptions";
  const forYou = feed === "for-you";

  // Показы считаются по входам в ленту: это базовая единица рекламной модели.
  useEffect(() => {
    track.visit();
  }, []);

  return (
    <>
      {/* на главной заголовок скрыт (лента говорит сама за себя), у
          посадочной страницы категории он видимый: без h1 страница для
          поисковика — набор картинок */}
      <h1
        className={
          heading
            ? "mx-auto w-full max-w-shell-wide px-4 pt-4 text-2xl font-extrabold sm:text-3xl"
            : "sr-only"
        }
      >
        {heading ??
          (subscriptions ? "Лента подписок" : forYou ? "По вашим интересам" : "Лента идей Pinly")}
      </h1>
      <CategoryChips active={category} feed={feed} />
      {promo}
      <div className="mx-auto w-full max-w-shell-wide px-4">
        {intro && (
          <p className="max-w-shell-text pb-6 text-sm leading-relaxed text-muted sm:text-[15px]">
            {intro}
          </p>
        )}
        {subscriptions ? (
          <SubscriptionsFeed />
        ) : forYou ? (
          <ForYouFeed />
        ) : (
          <InfiniteFeed
            key={category ?? "all"}
            category={category}
            initialPins={initialPins}
            initialCursor={initialCursor}
          />
        )}
      </div>
    </>
  );
}
