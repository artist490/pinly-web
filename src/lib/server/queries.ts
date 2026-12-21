// Поисковые запросы к Openverse для каждой категории ленты.
// Страницы ленты циклически обходят запросы категории — контент
// разнообразный, а каждый запрос кэшируется отдельно.

export const CATEGORY_QUERIES: Record<string, string[]> = {
  Интерьер: ["cozy interior design", "scandinavian living room", "wooden kitchen interior"],
  Рецепты: ["homemade food plating", "pasta dish", "baking bread"],
  Путешествия: ["mountain landscape travel", "old town europe street", "sea coast village"],
  Мода: ["street style fashion", "autumn outfit", "minimal fashion look"],
  Искусство: ["watercolor painting", "linocut print", "sketchbook art"],
  Природа: ["foggy forest", "mountain lake sunrise", "flower field"],
  Архитектура: ["brutalist architecture", "modern villa", "staircase architecture"],
  Рукоделие: ["knitting wool", "ceramics handmade pottery", "macrame"],
  Фитнес: ["yoga pose", "outdoor running trail", "gym workout"],
  "Книги и рабочее место": ["reading nook books", "home library shelf", "desk workspace"],
  // Мемы ищутся в Wikimedia Commons (см. MEME_QUERIES в feed.ts): там лежат
  // свободные мемы с лицензией, а Openverse по слову «meme» отдаёт в основном
  // научные статьи и скриншоты.
  Мемы: ["internet meme", "funny cat", "reaction face"],
  // Wallhaven ищет по одному слову: фраза «abstract wallpaper» даёт 0
  // результатов, а «abstract» — больше 14 тысяч.
  Обои: ["abstract", "nature", "city", "minimal", "neon"],
  // NASA images ищет по тексту; эти же слова — запасной запрос в Commons.
  Космос: ["nebula", "galaxy", "planet", "space telescope"],
};

// Общая ротация для ленты без категории.
export const ALL_QUERIES: string[] = Object.values(CATEGORY_QUERIES).flat();

export function queriesFor(category?: string): string[] {
  if (!category) return ALL_QUERIES;
  return CATEGORY_QUERIES[category] ?? [category];
}

// Запросы для мемов в Wikimedia Commons. Отдельно от CATEGORY_QUERIES, потому
// что это английские поисковые фразы под поиск файлов, а не теги Openverse.
export const MEME_QUERIES = [
  "internet meme",
  "Doge meme",
  "reaction meme",
  "funny meme",
  "rage comic",
  "cat meme",
];
