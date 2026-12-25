"use client";

// Действия вокруг пина: скачать и поделиться. Всё остальное — копирование
// ссылки, код для встраивания, соцсети и отправка в чат — живёт в листе
// «Поделиться»: на мобильном пять текстовых ссылок в ряд занимали три строки
// и оттесняли «Сохранить» вниз.

import { useEffect, useState } from "react";
import { pinDisplayTitle, type Pin } from "@/lib/pin";
import { copyToClipboard, currentPageUrl, nativeShare } from "@/lib/share";
import { useUser } from "@/lib/state/session";
import { SendPinDialog } from "@/components/chat/SendPinDialog";
import {
  IconCheck,
  IconCode,
  IconDownload,
  IconLink,
  IconMessage,
  IconShare,
} from "@/components/ui/Icons";

// Кнопка в ряду действий: 44 × 44, одинаковый вес и высота у всех четырёх.
export const ACTION_BUTTON =
  "grid h-11 w-11 shrink-0 place-items-center rounded-full text-muted transition-colors hover:bg-surface hover:text-foreground active:scale-95 active:bg-surface-hover";

// Код для встраивания на чужой сайт (план расширения, C1): iframe лёгкой
// карточки /embed/pin/<id>. Размер под пин-карточку: узкая колонка.
function embedCode(): string {
  const id = currentPageUrl().split("/pin/")[1]?.split(/[?#]/)[0] ?? "";
  return `<iframe src="${window.location.origin}/embed/pin/${id}" width="480" height="640" frameborder="0" scrolling="no" allowfullscreen></iframe>`;
}

// Deeplinks соцсетей: у каждого свой параметр текста, поэтому карта одна.
const SHARE_NETWORKS = {
  telegram: (url: string, text: string) =>
    `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`,
  whatsapp: (url: string, text: string) =>
    `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`,
  vk: (url: string, text: string) =>
    `https://vk.com/share.php?url=${encodeURIComponent(url)}&title=${encodeURIComponent(text)}`,
} as const;

type ShareNetwork = keyof typeof SHARE_NETWORKS;

const SHEET_ITEM =
  "flex min-h-11 w-full items-center gap-3 rounded-2xl px-3 text-left text-sm font-medium hover:bg-surface-hover";

export function PinActions({ pin }: { pin: Pin }) {
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  const [sendOpen, setSendOpen] = useState(false);
  const { user, ready, enabled } = useUser();

  // Escape закрывает лист: мышью он закрывается подложкой.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  // Свои пины: файл на нашем домене — download сработает нативно.
  // Openverse: прокси с Content-Disposition. У моков — кнопки нет.
  const downloadHref = pin.sourceUrl
    ? pin.sourceUrl.startsWith("/")
      ? pin.sourceUrl
      : `/api/img/download?u=${encodeURIComponent(pin.sourceUrl)}`
    : null;

  const copyLink = () => {
    if (!copyToClipboard(currentPageUrl())) return;
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const openShare = (network: ShareNetwork) => {
    window.open(
      SHARE_NETWORKS[network](currentPageUrl(), `${pinDisplayTitle(pin)} — Pinly`),
      "_blank",
      "noopener,noreferrer",
    );
    setOpen(false);
  };

  // Системное меню — если оно есть; иначе открываем свой лист, и человек
  // сам выбирает, куда нести ссылку.
  const shareOrSheet = () => {
    if (nativeShare({ title: pinDisplayTitle(pin), url: currentPageUrl() })) return;
    setOpen(true);
  };

  return (
    <>
      {downloadHref && (
        <a href={downloadHref} download aria-label="Скачать картинку" title="Скачать" className={ACTION_BUTTON}>
          <IconDownload size={22} />
        </a>
      )}
      <button
        type="button"
        onClick={shareOrSheet}
        aria-label="Поделиться"
        title="Поделиться"
        aria-haspopup="dialog"
        aria-expanded={open}
        className={ACTION_BUTTON}
      >
        <IconShare size={22} />
      </button>

      {/* Копия ссылки в один клик: у пина уже есть og:image и og:title, так что
          ссылка из буфера сразу раскрывается карточкой в мессенджере. */}
      <button
        type="button"
        onClick={copyLink}
        aria-label="Скопировать ссылку"
        title={copied ? "Ссылка скопирована" : "Скопировать ссылку"}
        className={ACTION_BUTTON}
      >
        {copied ? <IconCheck size={22} /> : <IconLink size={22} />}
      </button>

      {open && (
        <div className="fixed inset-0 z-[70]">
          <button
            type="button"
            aria-label="Закрыть"
            onClick={() => setOpen(false)}
            className="absolute inset-0 bg-black/50"
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Поделиться"
            className="absolute inset-x-0 bottom-0 rounded-t-3xl border-t border-border-soft bg-background p-3 pb-8 shadow-overlay sm:inset-x-auto sm:bottom-auto sm:left-1/2 sm:top-1/2 sm:w-96 sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-3xl sm:border sm:p-4 sm:pb-4"
          >
            <p className="px-3 pb-2 pt-1 text-xs font-semibold uppercase tracking-wide text-muted">
              Поделиться
            </p>
            <button
              type="button"
              onClick={copyLink}
              aria-label="Копировать ссылку"
              className={`${SHEET_ITEM} ${copied ? "text-accent-strong" : ""}`}
            >
              {copied ? <IconCheck size={18} /> : <IconShare size={18} />}
              {copied ? "Ссылка скопирована" : "Копировать ссылку"}
            </button>
            <button
              type="button"
              aria-label="Скопировать код для встраивания"
              onClick={() => {
                if (copyToClipboard(embedCode())) {
                  setCopied(true);
                  setTimeout(() => setCopied(false), 2000);
                }
              }}
              className={SHEET_ITEM}
            >
              <IconCode size={18} />
              Встроить на сайт
            </button>
            {ready && enabled && user && (
              <button
                type="button"
                aria-label="Отправить в сообщении"
                onClick={() => {
                  setSendOpen(true);
                  setOpen(false);
                }}
                className={SHEET_ITEM}
              >
                <IconMessage size={18} />
                Отправить в сообщении
              </button>
            )}
            <div className="my-1 border-t border-border-soft" />
            {(
              [
                ["telegram", "Telegram"],
                ["whatsapp", "WhatsApp"],
                ["vk", "VK"],
              ] as const
            ).map(([network, label]) => (
              <button
                key={network}
                type="button"
                onClick={() => openShare(network)}
                className={SHEET_ITEM}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      <SendPinDialog open={sendOpen} pin={pin} onClose={() => setSendOpen(false)} />
    </>
  );
}
