// Главная страница. Оболочка отдаётся сразу, первая порция ленты — потоком
// под Suspense: внешние источники (Openverse, музеи, NASA и т.д.) не держат
// первый байт HTML. Категория — из ?category=, вкладки — из ?feed=.

import { Suspense } from "react";
import { connection } from "next/server";
import { cookies } from "next/headers";
import type { Metadata } from "next";
import { SESSION_COOKIE, getFeedPage } from "@/lib/server/feed";
import { HomeFeed } from "@/components/feed/HomeFeed";
import { AppBanner } from "@/components/layout/AppBanner";
import { PopularTags } from "@/components/ui/PopularTags";
import { SkeletonGrid } from "@/components/ui/SkeletonGrid";
import { CATEGORY_BY_NAME, categoryHref } from "@/lib/categories";
import { pageMetadata } from "@/lib/server/seo";

type Props = { searchParams: Promise<{ category?: string; feed?: string }> };

// У ленты по категории есть постоянный адрес /category/<slug> — именно его
// надо отдавать поисковику. Старый query-путь оставляем живым (ссылки уже
// разосланы), но каноник наводит на чистый URL, а robots.ts закрывает его от
// обхода. Редирект из серверного компонента под PPR превращается в meta-тег
// на уже отправленной оболочке, то есть честного 308 краулер не увидит.
export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const { category, feed } = await searchParams;
  if (feed === "subscriptions") {
    return pageMetadata({ title: "Лента подписок", path: "/", noIndex: true });
  }
  if (feed === "for-you") {
    return pageMetadata({ title: "По вашим интересам", path: "/", noIndex: true });
  }
  if (!category) return { alternates: { canonical: "/" } };
  const page = CATEGORY_BY_NAME[category];
  // Неизвестная категория — без своего заголовка: страница отдаёт ленту, но
  // в индекс под таким названием идти нельзя.
  if (!page) return { alternates: { canonical: categoryHref(category) } };
  return pageMetadata({ title: page.title, description: page.description, path: categoryHref(category) });
}

async function HomeContent({ searchParams }: Props) {
  const { category, feed } = await searchParams;

  // Вкладки «Подписки» и «По вашим интересам» грузит клиент: у них свои
  // эндпоинты и своё состояние.
  if (feed === "subscriptions" || feed === "for-you") return <HomeFeed feed={feed} />;

  await connection();
  const session = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
  const first = await getFeedPage({ category, session });
  return (
    <HomeFeed
      category={category}
      initialPins={first.pins}
      initialCursor={first.nextCursor}
      promo={<AppBanner />}
    />
  );
}

export default function Home({ searchParams }: Props) {
  // connection() — внутри Suspense, а не в корне: статическая оболочка и
  // скелетон уходят первым байтом, лента с внешними источниками доезжает
  // потоком. Тренды — отдельной Suspense-границей, чтобы поход в бэкенд
  // не задерживал ленту.
  return (
    <>
      <Suspense fallback={<SkeletonGrid />}>
        <HomeContent searchParams={searchParams} />
      </Suspense>
      <Suspense fallback={null}>
        <PopularTags />
      </Suspense>
    </>
  );
}
