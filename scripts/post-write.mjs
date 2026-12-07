// Генерация поста по шаблону docs/ai-content-maker.md и примеру docs/posts/seo-vs-ads.md
//
// Использование:
//   node scripts/post-write.mjs --theme "Маркетплейс vs свой сайт vs приложение"
//   node scripts/post-write.mjs --date 2026-12-07 --theme "..."
//
// Результат: docs/posts/YYYY-MM-DD-тема.md

import { readFile, writeFile, mkdir } from "node:fs/promises";
import { join, basename } from "node:path";

const DOCS = "docs";
const POSTS_DIR = join(DOCS, "posts");
const TEMPLATE = join(DOCS, "ai-content-maker.md");
const BRIEF = join(DOCS, "channel-brief.md");
const PLAN = join(DOCS, "content-plan-week-1.md");
const EXAMPLE = join(POSTS_DIR, "seo-vs-ads.md");

function slugify(text) {
  return text
    .toLowerCase()
    .replace(/[^\w\s-]/g, "")
    .trim()
    .replace(/\s+/g, "-")
    .slice(0, 60);
}

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--theme" || a === "-t") args.theme = argv[++i];
    else if (a === "--date" || a === "-d") args.date = argv[++i];
    else if (a === "--format" || a === "-f") args.format = argv[++i];
  }
  return args;
}

function extractSection(file, startMarker, endMarker) {
  const lines = file.split("\n");
  let collecting = false;
  const out = [];
  for (const line of lines) {
    if (line.includes(startMarker)) { collecting = true; continue; }
    if (collecting && line.includes(endMarker)) break;
    if (collecting) out.push(line);
  }
  return out.join("\n").trim();
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.theme) {
    console.error("Укажите тему: node scripts/post-write.mjs --theme \"Тема поста\"");
    process.exit(1);
  }

  const date = args.date || new Date().toISOString().slice(0, 10);
  const slug = slugify(args.theme);
  const fileName = `${date}-${slug}.md`;
  const outPath = join(POSTS_DIR, fileName);

  // Читаем контекст
  const [template, brief, plan] = await Promise.all([
    readFile(TEMPLATE, "utf8"),
    readFile(BRIEF, "utf8"),
    readFile(PLAN, "utf8").catch(() => ""),
  ]);

  // Находим пост в контент-плане по дате или теме
  const planLine = plan.split("\n").find(
    (l) => l.includes(date) || l.includes(slug) || l.includes(args.theme)
  );
  const planContext = planLine ? `Контекст из контент-плана: ${planLine.trim()}` : "";

  // Собираем инструкцию для генерации
  const instruction = `
Ты — профессиональный контент-мейкер. Напиши пост для ВКонтакте по следующему brief:

${brief}

${planContext}

Тема поста: ${args.theme}
Формат: ${args.format || "сравнение / экспертный пост"}

Требования к оформлению (из ai-content-maker.md):
1. Заголовок с эмодзи и вопросом.
2. Вступление-сценарий с хуком.
3. Два варианта с эмодзи-маркерами: преимущества (буллеты •), затем недостатки.
4. Таблица сравнения (где применимо).
5. Раздел «Использовать оба вместе» с эмодзи-маркером (где применимо).
6. Пример для бизнеса — конкретная ниша + два направления.
7. «Когда не стоит делать ставку только на один канал».
8. Итог: что выбрать в каких случаях.
9. Разделитель: ________________________________________
10. Вопрос к аудитории с пронумерованными вариантами ответа и эмодзи.
11. Призыв к действию + контакт + 📩.

Тон: деловой и экспертный. Без излишней эмоциональности, с полезной конкретикой.
Аудитория: владельцы МСБ, фрилансеры, маркетологи, SMM-специалисты.
Платформа: ВКонтакте.

Напиши готовый пост в формате Markdown. Только текст поста, без вводных фраз.
`;

  await mkdir(POSTS_DIR, { recursive: true });

  // В реальном использовании здесь вызов LLM. Пока сохраняем заготовку с инструкцией,
  // чтобы пользователь видел структуру и мог донаписать или передать в ИИ.
  const content = `# Пост: ${args.theme}\n\nДата: ${date}\nСтатус: черновик\n\n---\n\n${instruction}\n\n---\n\n*Сгенерировано скриптом scripts/post-write.mjs*`;

  await writeFile(outPath, content, "utf8");
  console.log(`Пост создан: ${outPath}`);
  console.log("Инструкция для генерации сохранена в файле. Передайте её в ИИ для написания текста.");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
