// Страница для iframe: /embed/pin/<id>. Без шапки, подвала и аналитических
// обвязок — чужой сайт отдаёт свой трафик, а не весит наш скрипт.
// CSP/X-Frame-Options для /embed/* ослаблены в next.config.ts: обычные
// страницы по-прежнему нельзя встроить (кликджекинг), эта — можно.

import { Suspense } from "react";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { getPinById } from "@/lib/server/feed";
import EmbedPinContent from "./EmbedPinContent";

type Props = { params: Promise<{ id: string }> };

// Блокирующий сегмент — тот же приём, что у /pin/[id] и /qr: клиентские
// обвязки читают путь через usePathname, и статическую оболочку тут не собрать.
export const instant = false;

export const metadata = {
  // сама страница встраивания в поиск не нужна
  robots: { index: false, follow: false },
};

export default async function EmbedPinPage({ params }: Props) {
  const { id } = await params;
  // тот же приём, что у /pin/[id]: getPinById читает дисковый кэш с Date.now()
  await connection();
  const pin = await getPinById(id);
  if (!pin) notFound();
  return (
    <Suspense fallback={null}>
      <EmbedPinContent pin={pin} />
    </Suspense>
  );
}
