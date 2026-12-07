// Адаптация поста под разные платформы (Телеграм, Дзен, VC.ru, Хабр)
//
// Использование:
//   node scripts/post-adapt.mjs --file docs/posts/2026-12-07-marketplace-vs-sayt.md
//   node scripts/post-adapt.mjs --file docs/posts/2026-12-07-marketplace-vs-sayt.md --platform telegram

import { readFile, writeFile, mkdir } from "node:fs/promises";
import { join, basename, extname } from "node:path";

const POSTS_DIR = "docs/posts";
const ADAPTED_DIR = "docs/posts/adapted";

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--file" || a === "-f") args.file = argv[++i];
    else if (a === "--platform" || a === "-p") args.platform = argv[++i];
    else if (a === "--all") args.all = true;
  }
  return args;
}

const PLATFORMS = {
  telegram: {
    name: "Telegram",
    maxLength: 4096,
    features: ["ссылки", "эмодзи", "форматирование", "кнопки"],
  },
  zen: {
    name: "Яндекс Дзен",
    maxLength: 10000,
    features: ["заголовок", "анонс", "картинка", "теги"],
  },
  vc: {
    name: "VC.ru",
    maxLength: 5000,
    features: ["заголовок", "リード", "теги", "хабы"],
  },
  habr: {
    name: "Habr",
    maxLength: 60000,
    features: ["заголовок", "аннотация", "теги", "хабы", "код"],
  },
};

function adaptForTelegram(content, title) {
  // Telegram: короче, больше эмодзи, прямая ссылка на источник
  return `🔹 ${title}\n\n${content}\n\n📩 Подробности — в нашем канале ВКонтакте.`;
}

function adaptForZen(content, title) {
  // Дзен: нужен заголовок + анонс + теги
  return `# ${title}\n\nАнонс: ${content.slice(0, 200)}...\n\n---\n\n${content}\n\n#вебразработка #SEO #бизнес #ИИ`;
}

function adaptForVC(content, title) {
  // VC.ru: заголовок +リード + хабы
  return `# ${title}\n\n${content}\n\n#веб-разработка #SEO #бизнес`;
}

function adaptForHabr(content, title) {
  // Habr: полная статья с аннотацией и хабами
  return `# ${title}\n\n## Аннотация\n\n${content.slice(0, 300)}...\n\n---\n\n${content}\n\n## Хабы\n\nВеб-разработка, SEO, Бизнес, Искусственный интеллект`;
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.file) {
    console.error("Укажите файл: node scripts/post-adapt.mjs --file docs/posts/...md");
    process.exit(1);
  }

  const content = await readFile(args.file, "utf8");
  const titleLine = content.split("\n").find((l) => l.startsWith("# "));
  const title = titleLine ? titleLine.replace("# ", "").trim() : basename(args.file, extname(args.file));

  const platforms = args.all ? Object.keys(PLATFORMS) : (args.platform ? [args.platform] : Object.keys(PLATFORMS));

  await mkdir(ADAPTED_DIR, { recursive: true });

  for (const platform of platforms) {
    if (!PLATFORMS[platform]) {
      console.warn(`Платформа не поддерживается: ${platform}`);
      continue;
    }

    let adapted;
    switch (platform) {
      case "telegram": adapted = adaptForTelegram(content, title); break;
      case "zen": adapted = adaptForZen(content, title); break;
      case "vc": adapted = adaptForVC(content, title); break;
      case "habr": adapted = adaptForHabr(content, title); break;
    }

    const baseName = basename(args.file, extname(args.file));
    const outPath = join(ADAPTED_DIR, `${baseName}-${platform}.md`);
    await writeFile(outPath, adapted, "utf8");
    console.log(`Адаптировано для ${PLATFORMS[platform].name}: ${outPath}`);
  }

  console.log(`\nВсего адаптировано: ${platforms.length} платформ`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
