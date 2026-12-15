import type { Metadata, Viewport } from "next";
import Script from "next/script";
// Onest — вариативный гротеск с кириллицей, мягче Geist и ближе к
// дружелюбному характеру Pinly. Fontsource кладёт woff2 локально, поэтому
// сборка не зависит от сети (в отличие от next/font/google).
import "@fontsource-variable/onest";
import { BoardsProvider } from "@/lib/state/boards";
import { LikesProvider } from "@/lib/state/likes";
import { UserProvider } from "@/lib/state/session";
import { ToastProvider } from "@/components/ui/Toast";
import { HydrationSignal } from "@/components/ui/HydrationSignal";
import { SwRegister } from "@/components/ui/SwRegister";
import { Header } from "@/components/layout/Header";
import { BottomNav } from "@/components/layout/BottomNav";
import { Footer } from "@/components/layout/Footer";
import { Splash } from "@/components/layout/Splash";
import { SeasonSnow } from "@/components/layout/SeasonSnow";
import { Onboarding } from "@/components/onboarding/Onboarding";
import { SITE_URL } from "@/lib/site";
import "./globals.css";


export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "Pinly — находите и сохраняйте идеи",
    template: "%s — Pinly",
  },
  description:
    "Визуальная лента идей: интерьер, рецепты, путешествия и многое другое. Сохраняйте понравившееся на доски.",
  openGraph: {
    type: "website",
    siteName: "Pinly",
    locale: "ru_RU",
    url: SITE_URL,
  },
  twitter: { card: "summary_large_image", title: "Pinly", creator: "@pinly" },
  robots: { index: true, follow: true },
  // Знак монохромный, а favicon не умеет читать data-theme сайта: вкладки
  // переключаются по системной теме (media), а сам интерфейс — по нашей.
  icons: {
    icon: [
      { url: "/icons/icon-light.png", type: "image/png", sizes: "32x32", media: "(prefers-color-scheme: light)" },
      { url: "/icons/icon-dark.png", type: "image/png", sizes: "32x32", media: "(prefers-color-scheme: dark)" },
    ],
    apple: "/icons/apple-icon.png",
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0e0f11" },
  ],
};

// suppressHydrationWarning на <html>: инлайн-скрипт темы ставит data-theme
// до гидрации — это ожидаемое расхождение, не баг.
export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ru" className="antialiased" suppressHydrationWarning>
      <head>
        {/* Тема до первой отрисовки: сохранённая или системная — без мигания.
            beforeInteractive, а не <script>: Next вставляет такой файл в head
            до первой отрисовки и гидрации, и тема не успевает мигнуть белым. */}
        <Script src="/js/theme-init.js" strategy="beforeInteractive" />
        {/* Стартовый экран, две фазы: когда документ загружен и шрифты готовы
            (но не раньше 600 мс, чтобы экран не мигал) — "burst", из заставки
            вылетает рой летучих мышей и она ещё держится 1.8 с; затем "hidden"
            — заставка тает. Максимум 5 с до "burst" — медленная сеть не
            запирает сайт. Внутри одной сессии заставка показывается один раз:
            флаг ставится в момент решения показать, поэтому перезагрузка прямо
            во время анимации её не возвращает (при втором заходе — "skipped",
            ни экрана, ни роя). Если скрипт упал, data-splash остаётся
            неустановленным и экран не показывается вовсе (см. .splash в
            globals.css). */}
        <script
          src="/js/splash-init.js"
          defer
        />
      </head>
      <body className="min-h-screen bg-background text-foreground">
        <Splash />
        <SeasonSnow />
        <Onboarding />
        <ToastProvider>
          <UserProvider>
            <BoardsProvider>
              <LikesProvider>
                <Header />
                <a
                  href="#content"
                  className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-[70] focus:rounded-full focus:bg-foreground focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-background"
                >
                  Перейти к содержимому
                </a>
                <main id="content">
                  {children}
                </main>
                <Footer />
                <BottomNav />
                <HydrationSignal />
                <SwRegister />
              </LikesProvider>
            </BoardsProvider>
          </UserProvider>
        </ToastProvider>
      </body>
    </html>
  );
}
