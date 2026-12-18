// Хосты картинок, которые в текущей сети отдают 403 через /api/img.
// Такие пины не показываем в ленте: на чистом кэше карточка остаётся
// пустой, а чужие апстримы лечить кодом нельзя. Список можно заменить
// через PINLY_BROKEN_IMG_HOSTS (через запятую) без пересборки проекта.

const DEFAULT_BROKEN_HOSTS = [
  "images.rawpixel.com",
  "thumb.wikimedia.org",
  "upload.wikimedia.org",
];

function brokenHosts(): string[] {
  const raw = process.env.PINLY_BROKEN_IMG_HOSTS;
  const hosts = raw === undefined ? DEFAULT_BROKEN_HOSTS : raw.split(",");
  return hosts.map((host) => host.trim().toLowerCase()).filter(Boolean);
}

export function isBrokenImageHost(host: string): boolean {
  const h = host.toLowerCase();
  return brokenHosts().some((blocked) => h === blocked || h.endsWith(`.${blocked}`));
}

export function isBrokenImageUrl(url: string): boolean {
  try {
    return isBrokenImageHost(new URL(url).host);
  } catch {
    return true;
  }
}
