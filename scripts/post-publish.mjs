// Публикация поста в ВКонтакте
//
// Использование:
//   node scripts/post-publish.mjs --file docs/posts/2026-12-07-marketplace-vs-sayt.md
//   node scripts/post-publish.mjs --file docs/posts/2026-12-07-marketplace-vs-sayt.md --dry-run
//
// Переменные окружения (.env.local):
//   VK_ACCESS_TOKEN — токен доступа к API ВКонтакте (с правами groups)
//   VK_GROUP_ID — ID группы/сообщества (без знака минус)

import { readFile } from "node:fs/promises";

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--file" || a === "-f") args.file = argv[++i];
    else if (a === "--dry-run") args.dryRun = true;
  }
  return args;
}

function readEnv() {
  // Простое чтение .env.local без зависимостей
  try {
    const fs = await import("node:fs");
    const content = fs.readFileSync(".env.local", "utf8");
    const vars = {};
    for (const line of content.split("\n")) {
      const match = line.match(/^([A-Z_]+)=(.*)$/);
      if (match) vars[match[1]] = match[2].replace(/^"|"$|^'|'$/g, "");
    }
    return vars;
  } catch {
    return {};
  }
}

async function publishToVK(text, groupId, accessToken, dryRun = false) {
  if (dryRun) {
    console.log("[DRY-RUN] Публикация в ВК:");
    console.log(text.slice(0, 300) + (text.length > 300 ? "..." : ""));
    console.log(`Группа: ${groupId}`);
    console.log("Режим: dry-run, пост не отправлен");
    return { success: true, dryRun: true };
  }

  if (!accessToken) {
    throw new Error("Не указан VK_ACCESS_TOKEN. Добавьте его в .env.local");
  }
  if (!groupId) {
    throw new Error("Не указан VK_GROUP_ID. Добавьте его в .env.local");
  }

  const res = await fetch("https://api.vk.com/method/wall.post", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      owner_id: `-${groupId}`,
      message: text,
      from_group: 1,
      access_token: accessToken,
      v: "5.199",
    }),
  });

  const data = await res.json();
  if (data.error) {
    throw new Error(`VK API error: ${data.error.error_msg} (code ${data.error.error_code})`);
  }
  return { success: true, postId: data.response.post_id };
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.file) {
    console.error("Укажите файл: node scripts/post-publish.mjs --file docs/posts/...md");
    process.exit(1);
  }

  const content = await readFile(args.file, "utf8");
  const env = readEnv();

  // Берем тело поста (после --- разделителя, если есть)
  const postBody = content.includes("---")
    ? content.split("---").slice(1).join("---").trim()
    : content;

  console.log(`Публикация: ${args.file}`);
  console.log(`Длина текста: ${postBody.length} символов`);

  const result = await publishToVK(
    postBody,
    env.VK_GROUP_ID,
    env.VK_ACCESS_TOKEN,
    args.dryRun
  );

  if (result.success) {
    if (result.dryRun) {
      console.log("Готово (dry-run). Уберите --dry-run для реальной публикации.");
    } else {
      console.log(`Опубликовано! ID поста: ${result.postId}`);
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
