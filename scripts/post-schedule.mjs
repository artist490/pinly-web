// Генерация расписания публикаций на неделю
//
// Использование:
//   node scripts/post-schedule.mjs --start 2026-12-07
//   node scripts/post-schedule.mjs --start 2026-12-07 --time 12:00
//
// Результат: docs/content-plan-week-N.md

import { writeFile, mkdir } from "node:fs/promises";
import { join } from "node:path";

const DOCS = "docs";
const PLAN_PATH = join(DOCS, "content-plan-week-1.md");

const WEEK_TOPICS = [
  { day: "Пн", topic: "Маркетплейс vs свой сайт vs приложение: что выбрать розничной компании", format: "Сравнение", time: "12:00" },
  { day: "Вт", topic: "GEO: как оптимизировать сайт под ответы ИИ-поиска (Яндекс, ChatGPT)", format: "Гайд / чек-лист", time: "12:00" },
  { day: "Ср", topic: "Что цитируют нейросети о продвижении бизнеса: исследование TexTerra", format: "Новость с комментарием", time: "12:00" },
  { day: "Чт", topic: "Отказ от ИИ-солюционизма: почему не всё стоит поручать нейросетям", format: "Экспертный пост", time: "12:00" },
  { day: "Пт", topic: "Как оценить, что контент реально работает: метрики, атрибуция, ROI", format: "Гайд", time: "12:00" },
  { day: "Сб", topic: "Форматы контента для ВКонтакте под разные бизнес-цели", format: "Гайд / подборка", time: "11:00" },
  { day: "Вс", topic: "Контент-план на 2026–2027 с учетом AI-поиска и бизнес-задач", format: "Гайд", time: "11:00" },
];

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--start" || a === "-s") args.start = argv[++i];
    else if (a === "--time" || a === "-t") args.time = argv[++i];
  }
  return args;
}

function addDays(date, days) {
  const d = new Date(date);
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

function dayName(date) {
  const d = new Date(date);
  const names = ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];
  return names[d.getDay()];
}

async function main() {
  const args = parseArgs(process.argv);
  const startDate = args.start || new Date().toISOString().slice(0, 10);
  const defaultTime = args.time || "12:00";

  await mkdir(DOCS, { recursive: true });

  let md = `# Контент-план на неделю (ВКонтакте)\n\n`;
  md += `**Платформа:** ВКонтакте (паблик / сообщество)\n`;
  md += `**Ниша:** веб-разработка, создание сайтов, SEO и продвижение, ИИ-инструменты\n`;
  md += `**Аудитория:** владельцы МСБ, фрилансеры, маркетологи и SMM-специалисты\n`;
  md += `**Тон:** деловой и экспертный\n`;
  md += `**Частота:** ежедневно, 7 постов\n`;
  md += `**Время публикации:** ${defaultTime} по MSK (будни), 11:00 (выходные)\n\n---\n\n`;

  md += `## Расписание по дням\n\n`;
  md += `| День | Дата | Время | Тема | Формат |\n`;
  md += `|------|------|-------|------|--------|\n`;

  for (let i = 0; i < 7; i++) {
    const date = addDays(startDate, i);
    const day = dayName(date);
    const topic = WEEK_TOPICS[i].topic;
    const format = WEEK_TOPICS[i].format;
    const time = day === "Сб" || day === "Вс" ? "11:00" : defaultTime;

    md += `| ${day} | ${date} | ${time} | ${topic} | ${format} |\n`;
  }

  md += `\n---\n\n## Краткое описание каждого поста\n\n`;

  for (let i = 0; i < 7; i++) {
    const date = addDays(startDate, i);
    const day = dayName(date);
    const topic = WEEK_TOPICS[i].topic;
    const format = WEEK_TOPICS[i].format;
    const slug = topic
      .toLowerCase()
      .replace(/[^\w\s-]/g, "")
      .trim()
      .replace(/\s+/g, "-")
      .slice(0, 50);

    md += `### ${day} — ${format}\n`;
    md += `**Тема:** ${topic}\n`;
    md += `**Дата:** ${date}\n`;
    md += `**Время:** ${day === "Сб" || day === "Вс" ? "11:00" : defaultTime}\n`;
    md += `**Файл:** \`docs/posts/${date}-${slug}.md\`\n\n`;
  }

  md += `---\n\n## Требования к оформлению каждого поста\n\n`;
  md += `Следовать шаблону из \`docs/ai-content-maker.md\` и примеру из \`docs/posts/seo-vs-ads.md\`:\n\n`;
  md += `1. **Заголовок** с эмодзи и вопросом.\n`;
  md += `2. **Вступление-сценарий** с хуком.\n`;
  md += `3. **Два варианта** с эмодзи-маркерами: преимущества (буллеты \`•\`), затем недостатки.\n`;
  md += `4. **Таблица сравнения** (где применимо).\n`;
  md += `5. **Раздел «Использовать оба вместе»** с эмодзи-маркером (где применимо).\n`;
  md += `6. **Пример для бизнеса** — конкретная ниша + два направления.\n`;
  md += `7. **«Когда не стоит делать ставку только на один канал».**\n`;
  md += `8. **Итог** — что выбрать в каких случаях.\n`;
  md += `9. **Разделитель:** \`________________________________________\`\n`;
  md += `10. **Вопрос к аудитории** с пронумерованными вариантами ответа и эмодзи.\n`;
  md += `11. **Призыв к действию** + контакт + эмодзи конверта (\`📩\`).\n\n`;

  md += `---\n\n## Где хранить готовые посты\n\n`;
  md += `Папка \`docs/posts/\` — каждый пост в отдельном \`.md\`-файле. Название файла: \`YYYY-MM-DD-тема.md\`.\n`;

  await writeFile(PLAN_PATH, md, "utf8");
  console.log(`Расписание создано: ${PLAN_PATH}`);
  console.log(`Начальная дата: ${startDate}`);
  console.log(`Всего постов: 7`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
