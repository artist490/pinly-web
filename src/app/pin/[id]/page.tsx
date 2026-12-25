import { Suspense } from "react";
import { connection } from "next/server";
import { cookies } from "next/headers";
import { SESSION_COOKIE } from "@/lib/server/backend";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { getPinById, getRelated } from "@/lib/server/feed";
import { pinDisplayDescription, pinDisplayTitle, pinImageSize, pinOgImageUrl } from "@/lib/pin";
import { SITE_URL, absoluteUrl } from "@/lib/site";
import { DEFAULT_OG_IMAGE, jsonLdText, pageMetadata } from "@/lib/server/seo";
import { PinDetail } from "@/components/pin/PinDetail";

type Props = { params: Promise<{ id: string }> };

// Пин тоже живёт в базе и внешних API: как у /board/[id], страница отдаётся
// на каждый запрос. Без этого Next 16.5 не даёт пререндерить usePathname в layout.
export const instant = false;

// await params и данные — динамический доступ внутри Suspense,
// чтобы оболочка страницы пререндерилась (шаблон Next 16).
async function PinContent({ params }: Props) {
  // Пин тянется из внешних API и дискового кэша с Date.now() —
  // connection() переводит рендер в серверный, без пререндера.
  await connection();
  const { id } = await params;
  const session = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
  const pin = await getPinById(id, session);
  if (!pin) notFound();
  const related = await getRelated(pin);
  const [w, h] = pinImageSize(pin);
  const displayTitle = pinDisplayTitle(pin);
  const displayDescription = pinDisplayDescription(pin);
  // Структурированные данные: страница пина — это CreativeWork с указанием
  // автора и лицензии (требование CC-лицензий, по которым идут источники).
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "VisualArtwork",
    name: displayTitle,
    ...(displayDescription ? { description: displayDescription } : {}),
    url: `${SITE_URL}/pin/${pin.id}`,
    image: absoluteUrl(pinOgImageUrl(pin) ?? DEFAULT_OG_IMAGE),
    artworkSurface: `${w}x${h}`,
    creator: { "@type": "Person", name: pin.author },
    ...(pin.license ? { license: pin.license.toUpperCase() } : {}),
    ...(pin.pageUrl ? { isBasedOn: pin.pageUrl } : {}),
    keywords: pin.tags.join(", "),
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: jsonLdText(jsonLd) }}
      />
      <PinDetail pin={pin} related={related} />
    </>
  );
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  // Как и PinContent: getPinById читает дисковый кэш с Date.now() —
  // без connection() пререндер метаданных падает на нестабильном значении.
  await connection();
  const { id } = await params;
  const session = (await cookies()).get(SESSION_COOKIE)?.value ?? null;
  const pin = await getPinById(id, session);
  if (!pin) return { title: "Пин не найден" };
  // og подписывает автора, когда описания нет — короткая строка вместо пустой
  return pageMetadata({
    title: pinDisplayTitle(pin),
    description: pinDisplayDescription(pin) || `Пин от ${pin.author} · ${pin.category}`,
    path: `/pin/${pin.id}`,
    imageUrl: pinOgImageUrl(pin),
    type: "article",
  });
}

export default function PinPage({ params }: Props) {
  return (
    <Suspense fallback={<p className="py-10 text-center text-sm text-muted">Загрузка…</p>}>
      <PinContent params={params} />
    </Suspense>
  );
}
