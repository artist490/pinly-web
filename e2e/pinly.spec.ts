import { readFileSync } from "node:fs";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// Пароль тестовых аккаунтов — фикстура, а не секрет; одна константа,
// чтобы строка не дублировалась в дюжине мест.
const TEST_PASSWORD = "secret12345";

// Три сценария, которые дороже всего ломать: лента, новый аккаунт с
// секретной доской и комментарий под пином. Всё — через интерфейс, как
// это делает человек; бэкенд при этом настоящий.

/**
 * Открыть страницу и дождаться гидрации.
 *
 * Сервер рисует кнопку сразу, и Playwright считает её кликабельной, а
 * слушателя ещё нет: клик до гидрации — тихий no-op. На холодной сборке
 * dev-сервера (то есть в CI, где каждый прогон начинает с нуля) так падал
 * «превью доски»: меню не открылось, тест ждал пункт списка минуту и
 * вываливался в «element not found» вместо внятной причины.
 *
 * Флаг ставим сами (src/components/ui/HydrationSignal.tsx): внутренний
 * `window.__NEXT_HYDRATED` существует только в сборке с `__NEXT_TEST_MODE`,
 * а такой сборки мы не делаем — ожидание него истекло бы на каждом шаге.
 *
 * reload() специально не трогает: часть проверок смотрит на состояние до
 * гидрации (заставка, серверный HTML), и ждать её там — значит врать над
 * проверяемым.
 */
const dismissOnboarding = async (page: Page) => {
 const onboarding = page.locator(".intro, .tour-card").first();
 // вступление после регистрации появляется на следующем тике после события
 await expect(onboarding).toBeVisible({ timeout: 500 }).catch(() => {});
 if ((await onboarding.count()) === 0) return;
 const start = page.getByRole("button", { name: "Начать сохранять" });
 if (await start.isVisible().catch(() => false)) {
 await start.click({ timeout: 1500 }).catch(() => {});
 }
 // тур открывается через ~0.6 с после вступления; ждём и закрываем
 const tour = page.locator(".tour-card");
 await expect(tour).toBeVisible({ timeout: 5000 }).catch(() => {});
 const skip = page.locator(".tour-skip");
 if (await skip.isVisible().catch(() => false)) await skip.click();
};

const open = async (
 page: Page,
 url: string,
 options?: Parameters<Page["goto"]>[1],
 keepOnboarding = false,
) => {
 await page.goto(url, options);
 await page.waitForFunction(() => window.__PINLY_HYDRATED === true, null, { timeout: 30_000 });
 if (keepOnboarding) return;
 // Онбординг перекрывает интерфейс: сценарные тесты его закрывают, чтобы
 // клики доходили до страницы. Тест онбординга передаёт keepOnboarding.
 await dismissOnboarding(page);
};

/** Последний код из письма. Доступен только при PINLY_MAIL_TRANSPORT=dev. */
const emailCode = async (page: Page, email: string): Promise<string> => {
  for (let attempt = 0; attempt < 50; attempt++) {
    const res = await page.request.get(
      `/api/auth/dev/code?email=${encodeURIComponent(email)}`,
    );
    if (res.ok()) return (await res.json()).code as string;
    await page.waitForTimeout(100);
  }
  throw new Error(`код подтверждения для ${email} не появился`);
};

/**
 * Регистрация через форму — два шага: аккаунт без сессии, затем код из письма.
 * Адрес читаем из уже заполненного поля, чтобы не дублировать его в тестах.
 */
const signUpAndConfirm = async (page: Page) => {
  const email = await page.getByLabel("Email", { exact: true }).inputValue();
  const submit = page.getByRole("button", { name: "Зарегистрироваться" });
  await submit.click();
  await expect(page.getByRole("heading", { name: "Проверьте почту" })).toBeVisible();
  const code = await emailCode(page, email);
  await page.getByLabel("Код из письма").fill(code);
  await page.getByRole("button", { name: "Подтвердить" }).click();
  await expect(page).toHaveURL("/boards?welcome=1");
};

const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;

test("лента открывается и показывает пины", async ({ page }) => {
  await open(page, "/");
  await expect(page.getByRole("heading", { level: 1, name: /Лента идей/ })).toBeVisible();
  // карточки — ссылки на страницы пинов; ждём хотя бы первую
  await expect(page.locator('main a[href^="/pin/"]').first()).toBeVisible();
  // ошибок гидрации в консоли быть не должно
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.reload();
  await expect(page.locator('main a[href^="/pin/"]').first()).toBeVisible();
  expect(errors).toEqual([]);

  // Клик по картинке обязан открывать пин: на десктопе слой действий карточки
  // перехватывал указатель, и карточка переставала быть ссылкой. Playwright
  // ждёт кликабельности, поэтому регрессия здесь упадёт сама, а не пройдёт
  // молча.
  await page.locator('main a[href^="/pin/"]').first().click();
  await expect(page).toHaveURL(/\/pin\/.+/);
});

test("заставка показывается один раз за сессию и не запирает скролл", async ({ page }) => {
  await open(page, "/");
  await expect(page.locator('main a[href^="/pin/"]').first()).toBeVisible();
  // в первый заход экран был (любая из фаз — on уже мог смениться hidden)
  expect(["on", "burst", "hidden"]).toContain(
    await page.evaluate(() => document.documentElement.dataset.splash),
  );

  await page.reload();
  // второй заход в той же сессии: ни экрана, ни роя мышей, сразу страница
  expect(await page.evaluate(() => document.documentElement.dataset.splash)).toBe("skipped");
  await expect(page.locator('main a[href^="/pin/"]').first()).toBeVisible({ timeout: 4000 });
  expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).not.toBe("hidden");
});

test("первый заход: вступление и подсказки по шагам", async ({ page }) => {
 await open(page, "/", undefined, true);
 const start = page.getByRole("button", { name: "Начать сохранять" });
 await expect(start).toBeVisible();
 await expect(page.locator(".intro")).toHaveAttribute("role", "dialog");
 await expect(page.locator("#intro-title")).toHaveText("Pinly");
 // пока вступление на экране, фон не прокручивается
 expect(await page.evaluate(() => getComputedStyle(document.body).overflow)).toBe("hidden");
 await start.click();
 const card = page.locator(".tour-card");
 await expect(card).toBeVisible({ timeout: 5000 });
 await expect(page.locator(".tour-count")).toHaveText(/Шаг \d+ из \d+/);
 await expect(page.locator(".tour-title")).toHaveText("Ищите словами или фото");
 await page.getByRole("button", { name: "Далее" }).click();
 await expect(page.locator(".tour-title")).toHaveText("Лента идей");
// подсветка стоит на карточке ленты, а не где-то ещё; переход
// top/left занимает 250 мс, поэтому дожидаемся совпадения, а не спим
await expect
 .poll(
 async () =>
 page.evaluate(() => {
 const pin = document.querySelector('main a[href^="/pin/"]');
 const spot = document.querySelector(".tour-spotlight");
 if (!pin || !spot) return false;
 const p = pin.getBoundingClientRect();
 const s = spot.getBoundingClientRect();
 return Math.abs(p.top - s.top) < 30 && Math.abs(p.left - s.left) < 30;
 }),
 { timeout: 3000 },
 )
 .toBe(true);
 await page.getByRole("button", { name: "Пропустить" }).click();
 await expect(page.locator(".tour-card")).toHaveCount(0);
 expect(await page.evaluate(() => localStorage.getItem("pinly:onboarding:tour"))).toBe("1");
 await page.reload();
 await page.waitForFunction(() => window.__PINLY_HYDRATED === true, null, { timeout: 30_000 });
 await expect(page.locator(".intro")).toHaveCount(0);
 await expect(page.locator(".tour-card")).toHaveCount(0);
});

test("регистрация, секретная доска и комментарий", async ({ page }) => {
  // 1. новый аккаунт
  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Тестовый Смоук");
  await page.getByLabel("Email", { exact: true }).fill(`smoke${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);  // после регистрации — к своим доскам
  // шапка увидела сессию без перезагрузки
  await expect(page.getByRole("button", { name: "Меню пользователя" })).toBeVisible();

  // 2. секретная доска
  await page.getByPlaceholder("Название новой доски…").fill(`Смоук ${stamp}`);
  await page.getByLabel("Секретная").check();
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  await expect(page.getByText(`Смоук ${stamp}`).first()).toBeVisible();
  await expect(page.getByText("Секретная").first()).toBeVisible();

  // 3. комментарий под пином
  // domcontentloaded: карточки тянут картинки с внешнего хоста, и на медленной
  // сети событие load может не дойти до нас вовсе
  await open(page, "/pin/pin-1", { waitUntil: "domcontentloaded" });
  const box = page.getByPlaceholder("Добавьте комментарий…");
  await box.fill(`Смоук-комментарий ${stamp}`);
  // exact: на странице пина есть и кнопка «Отправить в сообщении» (чат),
    // без exact строгий локатор находит оба
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.getByText(`Смоук-комментарий ${stamp}`)).toBeVisible();
  // и его можно удалить со страницы
  await page.getByRole("button", { name: "Удалить комментарий" }).first().click();
  await expect(page.getByText(`Смоук-комментарий ${stamp}`)).toHaveCount(0);
});

test("доска, созданная во время загрузки списка, остаётся на месте", async ({ page }) => {
  // После первого входа стартовые доски создаются последовательно (~полсекунды),
  // а форма на странице живёт с самого начала. Снапшот сервера, приехавший
  // позже, затирал доску, созданную в это окно: человек нажимал «Создать» и
  // видел, как она исчезает. Ответ списка целенаправленно задерживаем.
  const title = `Гонка ${stamp}`;
  // Гонка реальная: сервер отвечает на GET списка до того, как созданная доска
  // записана, но ответ доходит до клиента позже. Держим снапшот пустого списка
  // у экрана, а не задерживаем сам запрос — иначе сервер успеет увидеть новую
  // доску и проверять станет нечего.
  await page.route("**/api/boards", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    await new Promise((resolve) => setTimeout(resolve, 800));
    return route.fulfill({ response });
  });

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Гонка Смоук");
  await page.getByLabel("Email", { exact: true }).fill(`race${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);

  await page.getByPlaceholder("Название новой доски…").fill(title);
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  const link = page.locator('main a[href^="/board/"]').filter({ hasText: title });
  await expect(link).toBeVisible();
  // Дальше — сам момент гонки: задержанный снапшот доходит и заменяет список.
  // Без слияния доска пропадает из интерфейса, оставаясь на сервере.
  await page.waitForTimeout(1600);
  await expect(link).toBeVisible();
  // стартовые доски при этом на месте: слияние не отменяет снапшот
  await expect(page.locator('main a[href^="/board/"]')).toHaveCount(4);
});

test("поиск отвечает заголовком и результатами", async ({ page }) => {
  await open(page, `/search?q=${encodeURIComponent("кухня")}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Поиск");
  // поиск либо находит пины, либо честно сообщает, что ничего нет
  await expect(
    page
      .locator('main a[href^="/pin/"]')
      .first()
      .or(page.getByText(/ничего не нашлось/)),
  ).toBeVisible({ timeout: 20_000 });
  // и не должен попадать в индекс
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
});

test("выдача поиска листается курсором, а не обрывается первой страницей", async ({ page }) => {
  // Курсор у /api/feed есть и для q, но клиент его выбрасывал: «показано 20» и
  // тупик. Выдачу подменяем здесь же, в браузере, — проверка не должна
  // зависеть от того, что сегодня вернёт Openverse.
  const card = (n: number) => ({
    id: `srch${stamp}-p${n}`,
    title: `Пин ${n}`,
    description: "",
    category: "Интерьер",
    tags: [],
    author: "Источник",
    width: 800,
    height: 600,
    seed: `srch${stamp}${n}`,
    likes: 0,
  });
  const cursors: string[] = [];

  await page.route("https://images.weserv.nl/**", (route) =>
    route.fulfill({ status: 200, contentType: "image/png", body: TINY_PNG }),
  );
  await page.route("**/api/feed**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== "/api/feed") return route.continue();
    const cursor = url.searchParams.get("cursor") ?? "0";
    cursors.push(cursor);
    const first = cursor === "0";
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        pins: first ? [card(1), card(2)] : [card(3), card(4)],
        nextCursor: first ? 1 : null,
      }),
    });
  });

  const cards = page.locator(`main a[href^="/pin/srch${stamp}"]`);
  await open(page, `/search?q=${encodeURIComponent("кухня")}`);
  // Двух карточек на экран мало, сентинел остаётся видимым — вторая страница
  // приходит сама. Поэтому ждём финал, а не промежуток между запросами.
  await expect(cards).toHaveCount(4, { timeout: 20_000 });
  expect(cursors, "страницы листались не по одному курсору").toEqual(["0", "1"]);

  const hrefs = await cards.evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  expect(new Set(hrefs).size, "на стыке страниц остались дубли").toBe(hrefs.length);
  // счётчик в заголовке = сколько карточек показано, а не «всего в мире»
  await expect(page.getByRole("heading", { level: 1 })).toContainText("4");
  await expect(page.getByText("Это всё")).toBeVisible();
});

test("доска отдаёт превью для мессенджера и кнопку «Поделиться»", async ({ page, request, context }) => {
  // Мастер показывает работы клиенту ссылкой — проверка, что ссылка не
  // пустая: превью-картинка в серверном HTML и кнопка шаринга на своей доске.
  const title = `Портфолио ${stamp}`;

  // Картинку мок-пина отдаём локально: карточка сознательно исчезает при
  // ошибке загрузки (битая картинка — это отсутствие картинки), а
  // images.weserv.nl — чужая инфраструктура. Без стаба тест падает, когда у
  // хостинга плохой день, и это не имеет отношения к доске.
  await page.route("https://images.weserv.nl/**", (route) =>
    route.fulfill({ status: 200, contentType: "image/png", body: TINY_PNG }),
  );

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Мастер Смоук");
  await page.getByLabel("Email", { exact: true }).fill(`share${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  // пока сессия не поднята, доски уходят в localStorage
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);  // после регистрации — к своим доскам

  await page.getByPlaceholder("Название новой доски…").fill(title);
  await page.getByRole("button", { name: "Создать", exact: true }).click();

  // ссылка должна вести на серверный UUID, а не на временный b-…
  const link = page.locator('main a[href^="/board/"]').filter({ hasText: title });
  await expect(link).toHaveAttribute("href", /^\/board\/[0-9a-f-]{36}$/);
  const boardPath = (await link.getAttribute("href"))!;

  // domcontentloaded: карточки тянут картинки с внешнего хоста, и на медленной
  // сети событие load может не дойти до нас вовсе
  await open(page, "/pin/pin-1", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /^Доска для сохранения/ }).first().click();
  const boardItem = page.getByRole("menuitemcheckbox", { name: title });
  await expect(boardItem, "меню досок не открылось или список досок не доехал").toBeVisible();
  await boardItem.click();
  await expect(page.getByRole("button", { name: "Сохранено" })).toBeVisible();

  // og:image читаем из серверного HTML: боты мессенджеров cookies не носят.
  // Сначала — что сохранённая работа действительно видна в публичном срезе:
  // превью строится по первому пину, а PUT отвечает 204 раньше, чем очередь
  // SQLite успевает стать видна читателю. Без этого шага проверка превращалась
  // в гонку и падала ровно тогда, когда бэкенд занят регистрациями.
  const boardId = boardPath.split("/").pop()!;
  await expect
    .poll(
      async () => {
        const body = await (await request.get(`/api/boards/${boardId}/public`)).json();
        return body.board?.pins?.length ?? 0;
      },
      { timeout: 20_000 },
    )
    .toBeGreaterThan(0);

  const html = await (await request.get(boardPath)).text();
  expect(html).toContain('property="og:image" content="http');
  expect(html).toContain(`property="og:title" content="${title}`);
  // Содержимое доски едет с сервера: до серверного прохода в ответе не было ни
  // одной работы — ни для краулера, ни для донашивателя. Google и Яндекс JS
  // исполняют, а вот парсер, читающий payload целиком, раньше видел пустоту.
  expect((html.match(/href="\/pin\//g) ?? []).length, "в ответе доски нет ни одной работы").toBeGreaterThan(0);
  expect(html).toContain('"@type":"CollectionPage"');
  // собранные из чужих картинок доски обязаны отдавать кредиты тому, кто их
  // смотрит, а не прятать их на странице отдельного пина
  expect(html).toContain("Источники");

  await open(page, boardPath);
  await expect(page.getByRole("button", { name: "Поделиться" })).toBeVisible({ timeout: 40_000 });
  // сама карточка может быть ещё не видима (картинка едет через прокси),
  // но доска обязана показывать, что работа в ней одна
  await expect(page.locator("main").getByText(/1 пин/)).toBeVisible();
  await expect(page.locator('main a[href^="/pin/pin-1"]')).toHaveCount(1);

  // клик по «Поделиться» обязан положить в буфер ровно адрес этой доски
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: "Поделиться" }).click();
  await expect(page.getByText("Ссылка на доску скопирована")).toBeVisible();
  // порт берём из текущего адреса, иначе проверка привязана к 3000 и падает
  // на любом другом порту (прод-сборка, CI, параллельный запуск)
  const origin = new URL(page.url()).origin;
  // в ссылке обязана быть пометка канала: без неё весь трафик из чатов
  // прилетает в сводку как «напрямую», и «привёл мастер людей или нет»
  // становится неизмеримо
  expect(await page.evaluate("navigator.clipboard.readText()")).toBe(
    `${origin}${boardPath}?from=link`,
  );
  // после копирования остаётся подсказка, что с этой ссылкой делать: тост
  // живёт пару секунд, а объяснение нужно ровно в этот момент
  await expect(page.locator("main").getByText(/Отправьте этот адрес заказчику/)).toBeVisible();
});

test("профиль мастера приезжает витриной, а не «Загрузкой…»", async ({ page, request }) => {
  // Адрес /profile/<id> уже лежит в sitemap, но страница собиралась целиком
  // в браузере: поисковик индексировал пустоту ровно там, где мастер показывает
  // работы. Проверка анонимным запросом — cookies тестового браузера здесь
  // были бы самообманом, краулер носит пустые руки.
  const name = `Мастер Витрина ${stamp}`;
  const title = `Портфолио витрины ${stamp}`;

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill(name);
  await page.getByLabel("Email", { exact: true }).fill(`profile${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);

  await page.getByPlaceholder("Название новой доски…").fill(title);
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  await expect(page.locator('main a[href^="/board/"]').filter({ hasText: title })).toBeVisible();

  // Своя работа — чтобы у профиля было что показать и в og:image, и в ленте.
  const uploaded = await page.request.post("/api/pins", {
    multipart: {
      file: { name: "work.png", mimeType: "image/png", buffer: TINY_PNG },
      title: `Работа ${stamp}`,
    },
  });
  expect(uploaded.ok()).toBe(true);
  const uploadedPin = (await uploaded.json()).pin as { id: string };

  const uid = (await (await page.request.get("/api/auth/me")).json()).user.id as string;

  // Отложенная публикация: пин появляется на витрине только после локальной
  // модерации и векторизации (очередь jobs). Дожидаемся публичного списка,
  // иначе проверка превращается в гонку с воркером обработки.
  await expect
    .poll(
      async () => {
        const body = await (await request.get(`/api/users/${uid}/pins`)).json();
        return (body.pins as Array<{ id: string }>).some((p) => p.id === uploadedPin.id);
      },
      { timeout: 30_000 },
    )
    .toBe(true);

  const html = await (await request.get(`/profile/${uid}`)).text();
  expect(html, "в <title> нет имени мастера").toMatch(/<title>[^<]*Мастер Витрина/);
  expect(html).toMatch(/<h1[^>]*>[^<]*Мастер Витрина/);
  expect((html.match(/href="\/board\//g) ?? []).length, "в HTML профиля нет ни одной доски").toBeGreaterThan(0);
  expect(html).toContain(title);
  expect(html).toContain('"@type":"ProfilePage"');
  // Ссылка на профиль тоже уходит в чат — без превью она серая полоска текста.
  expect((html.match(/href="\/pin\/up-/g) ?? []).length, "в HTML профиля нет ни одной работы").toBeGreaterThan(0);
  expect(html).toContain('property="og:image" content="http');

  // Свой профиль остаётся приватным взглядом: витрина с кнопкой «Подписаться»
  // вместо редактора была бы прямым обманом.
  await open(page, `/profile/${uid}`);
  await expect(page.getByRole("button", { name: "Редактировать профиль" })).toBeVisible({
    timeout: 40_000,
  });
  await expect(page.getByRole("button", { name: /^Подписаться/ })).toHaveCount(0);
});

test("браузер считает визит и приход на доску по метке источника", async ({ page }) => {
  // Рекламная модель живёт на показах: если трекер не стреляет из браузера,
  // цифры в сводке означают только curl-проверки, а не поведение людей.
  const title = `Счётчик ${stamp}`;

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Счётчик Смоук");
  await page.getByLabel("Email", { exact: true }).fill(`track${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);  // после регистрации — к своим доскам

  await page.getByPlaceholder("Название новой доски…").fill(title);
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  const link = page.locator('main a[href^="/board/"]').filter({ hasText: title });
  await expect(link).toHaveAttribute("href", /^\/board\/[0-9a-f-]{36}$/);

  // переход «как из чата»: ссылка с меткой источника
  const boardPath = (await link.getAttribute("href"))!;
  await open(page, `${boardPath}?from=vk`);
  await expect(page.getByRole("button", { name: "Поделиться" })).toBeVisible({ timeout: 40_000 });

  // сводка под замком: нужен page.request, он разделит cookie со страницей
  const summary = await (await page.request.get("/api/ev/summary?days=1")).json();
  expect(summary.events.some((e: { name: string }) => e.name === "visit")).toBe(true);
  expect(summary.events.some((e: { name: string }) => e.name === "board_created")).toBe(true);
  // канал перехода ждём отдельно: «Поделиться» приезжает с сервера, а beacon
  // с ?from=vk отправляется только после гидрации — прочитать сводку сразу
  // означало бы спорить с сетью, а не проверять продукт
  await expect
    .poll(
      async () => {
        const s = await (await page.request.get("/api/ev/summary?days=1")).json();
        return s.boardViewSources.some((v: { source: string }) => v.source === "vk");
      },
      { timeout: 30_000, message: "board_view с ?from=vk не долетел до сводки" },
    )
    .toBe(true);
});

test("у категории есть постоянный адрес для поиска", async ({ page, request }) => {
  // Реклама кормится показами, показы — входом извне. Значит у ленты по
  // категории должен быть адрес, который можно отдать краулеру: со своим
  // заголовком, h1 в серверном HTML и каноником, не дублирующим главную.
  const res = await request.get("/category/interior");
  expect(res.ok()).toBe(true);
  const html = await res.text();
  expect(html).toContain("Интерьер");
  expect(html).toMatch(/<h1[^>]*>Интерьер/);
  const canonical = html.match(/rel="canonical" href="([^"]+)"/)?.[1];
  expect(canonical).toBeTruthy();
  expect(new URL(canonical!).pathname).toBe("/category/interior");

  // старый query-адрес остаётся живым (ссылки уже разосланы), но каноник
  // ведёт на чистый URL — иначе десять лент склеиваются в дубли
  const query = await request.get(`/?category=${encodeURIComponent("Рецепты")}`);
  expect(query.ok()).toBe(true);
  const queryCanonical = (await query.text()).match(/rel="canonical" href="([^"]+)"/)?.[1];
  expect(new URL(queryCanonical!).pathname).toBe("/category/recepty");

  // чипс над лентой ведут на чистые адреса
  await open(page, "/category/recepty", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("link", { name: "Интерьер" })).toHaveAttribute(
    "href",
    "/category/interior",
  );

  // выдуманная категория не должна попадать в индекс. Статус при этом 200:
  // под PPR оболочка уходит раньше, чем доходит до notFound(), и Next сам
  // добавляет странице noindex — проверяем именно его
  const bogus = await request.get("/category/net-takoi");
  expect(bogus.ok()).toBe(true);
  expect(await bogus.text()).toContain('content="noindex"');
});

test("мастер видит цифры своей доски", async ({ page, browser }) => {
  // Главное допущение продукта — «расшаренная доска приводит чужих людей».
  // Проверка, что мастеру это видно на его же доске, а не только владельцу
  // сайта в сводке.
  const title = `Цифры ${stamp}`;

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Мастер Цифр");
  await page.getByLabel("Email", { exact: true }).fill(`stats${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);  // после регистрации — к своим доскам

  await page.getByPlaceholder("Название новой доски…").fill(title);
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  const link = page.locator('main a[href^="/board/"]').filter({ hasText: title });
  await expect(link).toHaveAttribute("href", /^\/board\/[0-9a-f-]{36}$/);

  await open(page, (await link.getAttribute("href"))!, { waitUntil: "domcontentloaded" });
  const panel = page.getByText("Цифры доски");
  await expect(panel).toBeVisible({ timeout: 40_000 });
  await panel.click();
  // открывал доску пока только сам мастер — чужих открытий быть не должно,
  // и панель обязана сказать это прямо, а не нарисовать единицу
  await expect(page.getByText(/открывали только вы/)).toBeVisible();
  expect(await page.locator("details").textContent()).not.toContain("testclient");

  // чужая доска цифр не показывает: гость видит её как read-only
  const boardUrl = page.url();
  const anon = await browser.newPage();
  await anon.goto(boardUrl, { waitUntil: "domcontentloaded" });
  await expect(anon.getByText("Цифры доски")).toHaveCount(0);
  await anon.close();
});

test("заголовок пина не разрывает блок структурированных данных", async ({ page, request }) => {
  // Payload в названии: страница пина отдаётся без авторизации, а JSON-LD
  // вставляется как текст <script>. Если его не экранировать, закрывающий тег
  // из названия обрывает блок, и дальше браузер исполняет уже разметку
  // (stored XSS). Проверено живым запросом 2026-10-31 — тест нужен, чтобы это
  // не вернулось под видом «мелкой правки метаданных».
  const payload = `XSS ${Date.now()}</script><b class="xss">BB</b>`;
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==",
    "base64",
  );

  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Тихон Эксплоит");
  await page.getByLabel("Email", { exact: true }).fill(`xss${Date.now()}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);  // после регистрации — к своим доскам

  await open(page, "/pin/new");
  await page.setInputFiles('input[type="file"]', { name: "x.png", mimeType: "image/png", buffer: png });
  await page.getByPlaceholder("Название").fill(payload);
  await page.getByRole("button", { name: "Отправить на проверку" }).click();
  await expect(page).toHaveURL(/\/pin\/up-[0-9a-f]{32}$/);

  // ни одного «лишнего» узла из payload: экранирование обязано остаться в тексте
  await expect(page.locator("b.xss")).toHaveCount(0);
  const ld = page.locator('script[type="application/ld+json"]');
  await expect(ld).toHaveCount(1);
  // toContainText читает innerText, а у <script> он пустой: смотрим textContent
  const ldText = (await ld.textContent()) ?? "";
  expect(ldText).toContain("\\u003c/script\\u003e");
  expect(ldText).not.toContain("</script>");
  // и при этом заголовок виден читателю целиком — escape не портит содержимое
  await expect(page.getByRole("heading", { level: 1 })).toContainText("XSS");

  // Имя автора — тот же вход, что и заголовок пина, и оно тоже уходит в
  // JSON-LD серверного профиля (ProfilePage/Person). b.xss2: проверка, что
  // из payload не родился живой узел, а не просто «символы не потерялись».
  const evilName = 'Имя </script><b class="xss2">BB</b>';
  const renamed = await page.request.patch("/api/auth/me", { data: { display_name: evilName } });
  expect(renamed.ok()).toBe(true);
  const uid = (await (await page.request.get("/api/auth/me")).json()).user.id as string;

  const profileHtml = await (await request.get(`/profile/${uid}`)).text();
  // Захват внутри <script>…</script>: если экранирование сломано, блок
  // обрывается на первом же закрывающем теге и подстановки не дождаться.
  const ldBody =
    profileHtml.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)?.[1] ?? "";
  expect(ldBody, "в профиле не оказалось блока структурированных данных").toContain(
    '"@type":"ProfilePage"',
  );
  expect(ldBody).toContain("\\u003c/script\\u003e");
  expect(ldBody).not.toContain("</script>");
  expect(profileHtml).not.toContain('<b class="xss2">');
});

// ── поиск по фото ────────────────────────────────────────────────────────

// 1×1 PNG: настоящая сигнатура, которую проходит sniffImageType на сервере.
const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

const sendPhoto = (
  request: APIRequestContext,
  buffer: Buffer,
  headers?: Record<string, string>,
) =>
  request.post("/api/search/image", {
    multipart: { file: { name: "photo.png", mimeType: "image/png", buffer } },
    ...(headers ? { headers } : null),
  });

test("личные разделы закрыты от индекса — и в meta, и в robots.txt", async ({ request }) => {
  // Страницы-«тонкие» разделы без сессии показывают «Войдите», а с сессией
  // светили бы чужие данные. Инвентарь здесь, чтобы новый личный раздел не
  // забыли закрыть через полгода.
  const privatePaths = ["/media", "/notifications", "/messages", "/subscriptions", "/boards", "/search"];
  for (const path of privatePaths) {
    const res = await request.get(path);
    expect(res.ok(), path).toBeTruthy();
    expect(await res.text(), path).toContain("noindex");
  }
  const robots = await request.get("/robots.txt").then((r) => r.text());
  for (const path of privatePaths) expect(robots, path).toContain(`Disallow: ${path}`);
});

test("лента не отдаёт моки поисковику", async ({ request }) => {
  // Мок-лента — страховка на отказ внешних API: picsum-случайность с
  // выдуманными авторами и нарисованными лайками. Обещать её индексу нельзя.
  const map = await request.get("/sitemap.xml").then((r) => r.text());
  expect(map).toContain("/category/");
  expect(map).not.toContain("/pin/pin-");
});

test("после регистрации видно, что делать со своими досками", async ({ page }) => {
  // Гипотеза «Кабинет мастера» начинается здесь: человек должен увидеть, что у
  // него уже есть доски и что ссылкой на них делятся с заказчиком.
  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Новый Мастер");
  await page.getByLabel("Email", { exact: true }).fill(`welcome${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);

  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);
  const note = page.getByText(/Это ваши доски/);
  await expect(note).toBeVisible();
  await page.getByRole("button", { name: "Понятно" }).click();
  await expect(note).toHaveCount(0);
  // подсказка не оставляет после себя параметр в адресе
  await expect(page).toHaveURL("/boards");
});

test("показ пина и сохранение в доску долетают до счётчика", async ({ page }) => {
  // Модель рекламная: платят за показы индексируемых страниц. pin_view раньше
  // не отправлялся вовсе, а pin_save — без board нельзя отличить от «создал
  // доску».
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/api/ev?")) sent.push(new URL(r.url()).search);
  });

  await open(page, "/pin/pin-1", { waitUntil: "domcontentloaded" });
  await expect.poll(() => sent.some((q) => q.includes("name=pin_view") && q.includes("pin=pin-1"))).toBe(
    true,
  );

  await page.getByRole("button", { name: /^Доска для сохранения/ }).first().click();
  const item = page.getByRole("menuitemcheckbox").first();
  await item.waitFor();
  await item.click();
  await expect
    .poll(() => sent.some((q) => q.includes("name=pin_save") && q.includes("board=")))
    .toBe(true);
});

test("жалоба с чужой страницы доходит до сводки", async ({ page }) => {
  // Кнопка «Пожаловаться» бессмысленна, если сигнал остаётся на экране:
  // проверяем весь путь — клик → событие report (пин + причина) → блок reports
  // в сводке, которую читает владелец.
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/api/ev?")) sent.push(new URL(r.url()).search);
  });

  await open(page, "/pin/pin-1", { waitUntil: "domcontentloaded" });
  // Жалоба живёт в меню «…» рядом с «Сохранить», а не ссылкой под описанием.
  await page.getByRole("button", { name: "Ещё" }).click();
  await page.getByRole("menuitem", { name: "Пожаловаться" }).click();
  await page.getByRole("menuitem", { name: "Спам или реклама" }).click();
  // Отправка — только после подтверждения: случайный клик не должен молчать.
  await page.getByRole("menu").getByRole("button", { name: "Отправить", exact: true }).click();
  await expect
    .poll(() =>
      sent.some((q) => q.includes("name=report") && q.includes("pin=pin-1") && q.includes("source=spam")),
    )
    .toBe(true);
  // «Отмечено» приходит тостом: меню к этому моменту уже закрыто.
  await expect(page.getByText(/Отмечено:/)).toBeVisible();

  // сводка под замком: регистрируемся и читаем её тем же контекстом
  await open(page, "/signup");
  await page.getByLabel("Имя", { exact: true }).fill("Владелец Смоук");
  await page.getByLabel("Email", { exact: true }).fill(`owner${stamp}@example.test`);
  await page.getByLabel("Пароль", { exact: true }).fill(TEST_PASSWORD);
  await page.getByRole("checkbox").check();
  await signUpAndConfirm(page);
  await expect(page).toHaveURL("/boards?welcome=1");
 await dismissOnboarding(page);

  const summary = await (await page.request.get("/api/ev/summary?days=1")).json();
  const hit = summary.reports.find((x: { pin: string }) => x.pin === "pin-1");
  expect(hit?.reason, "жалоба не попала в сводку").toBe("spam");
});

test("режим «по фото» открывается из поиска и держит форму", async ({ page }) => {
  await open(page, "/search?by=image");
  await expect(page.getByRole("heading", { level: 1, name: "Поиск по фото" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Добавить фото/ })).toBeVisible();
  // переключение режима не теряет набранный запрос
  await open(page, "/search?q=sofa&by=image");
  await expect(page.getByRole("link", { name: "По тексту" })).toHaveAttribute("href", /q=sofa/);
});

test("поле, режим и источник фото — в одной строке, а не на разных концах экрана", async ({ page }) => {
  await open(page, "/search?q=sofa");
  const field = page.getByLabel("Поиск пинов");
  await expect(field).toBeVisible();
  // в шапке поля больше нет: два одинаковых ввода на одной странице — это два
  // места, где искать
  await expect(field).toHaveCount(1);
  const box = await field.boundingBox();
  const tabs = await page.getByRole("navigation", { name: "Режим поиска" }).boundingBox();
  expect(box && tabs && Math.abs(box.y - tabs.y) < 40).toBeTruthy();
  // и поле не растянуто на весь экран
  expect(box?.width).toBeLessThan(700);
});

test("меню источников фото: камера, файл, буфер — открывается сразу по pick=1", async ({ page }) => {
  const menu = page.getByRole("menu");
  const trigger = page.getByRole("button", { name: /Добавить фото|Фото/ });
  // Вступление новому посетителю закрывается кликом, а любой клик вне меню
  // закрывает и его, сбрасывая pick=1. Поэтому сначала проходим вступление,
  // затем входим в режим по ссылке — иначе тест проверяет онбординг.
  await open(page, "/", undefined, true);
  await dismissOnboarding(page);
  await open(page, "/search?by=image&pick=1");
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /Камера/ })).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /Файл с компьютера/ })).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /Из буфера обмена/ })).toBeVisible();

  // Меню открыто ещё на сервере, поэтому первый клик обязан его закрыть.
  // Слушатели клика и Escape появляются только после гидрации — её уже
  // дождался open(); без этого шага «нажал Escape — закрылось» превращалось
  // в гонку с загрузкой скрипта.
  await trigger.click();
  await expect(menu).toHaveCount(0);
  // закрыли — флаг сбрасывается, чтобы перезагрузка не открывала меню заново
  await expect(page).toHaveURL("/search?by=image");

  await trigger.click();
  await expect(menu).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
});

test("поиск по фото отвечает честным статусом и объясняет по-русски", async ({ request }) => {
  // Мусор с расширением .png — 400, и именно это проверка порядка: ошибка
  // клиента важнее конфигурации сервера, иначе без ключа был бы всегда 503.
  const garbage = await sendPhoto(request, Buffer.from("<html><script>alert(1)</script></html>"));
  expect(garbage.status()).toBe(400);
  expect((await garbage.json()).error).toContain("не читается");

  const huge = await sendPhoto(request, Buffer.alloc(6 * 1024 * 1024, 1));
  expect(huge.status()).toBe(413);
  expect((await huge.json()).error).toContain("5 МБ");

  // Настоящая картинка: настройка зависит от env сервера, поэтому проверяем
  // контракт, а не конкретный статус — 500 тут быть не может никогда.
  const real = await sendPhoto(request, TINY_PNG);
  expect([200, 502, 503]).toContain(real.status());
  const body = await real.json();
  if (real.status() === 200) {
    expect(Array.isArray(body.pins)).toBe(true);
    expect(typeof body.indexed).toBe("number");
  } else {
    expect(typeof body.error).toBe("string");
    expect(body.error.length).toBeGreaterThan(10);
  }
});

test("поиск по фото ограничили по частоте: он платный", async ({ request }) => {
  // Каждый запрос — вызов платного API эмбеддингов. Корзина — первый адрес из
  // X-Forwarded-For, поэтому тест берёт свой адрес и не мешает остальным.
  // Случайный последний октет может совпасть с чужой корзиной — тогда 429
  // придёт раньше, что тесту и нужно.
  const bucket = { "x-forwarded-for": `203.0.113.${1 + Math.floor(Math.random() * 254)}` };
  const statuses: number[] = [];
  for (let i = 0; i < 24 && !statuses.includes(429); i++) {
    const res = await sendPhoto(request, TINY_PNG, bucket);
    statuses.push(res.status());
  }
  expect(statuses).toContain(429);
  expect(statuses[statuses.length - 1]).toBe(429);
});

// ── видео и слайды ──────────────────────────────────────────────────────

const CLIP = readFileSync("e2e/fixtures/clip.mp4");

test("пин с видео и слайдами листается и не ломает сетку", async ({ page }) => {
  // Сценарий мастера: снять украшение в движении, добавить чертёж вторым
  // слайдом и отправить это в ленту. Проверяем и серверную часть (обложка,
  // постер, витрина без JS), и перелистывание пальцем, мышью и клавиатурой —
  // через форму, как это делает человек.
  //
  // request-фикстура здесь не годится: у неё свой cookie-джар, и страница
  // создания пина не пустила бы анонима. page.request — та же сессия, что у
  // браузера.
  const email = `slides-${stamp}@example.test`;
  const registered = await page.request.post("/api/auth/register", {
    data: { email, password: TEST_PASSWORD, consent: true, display_name: "Мастер слайдов" },
  });
  expect(registered.ok()).toBe(true);
  const verified = await page.request.post("/api/auth/verify-email", {
    data: { email, code: await emailCode(page, email) },
  });
  expect(verified.ok()).toBe(true);

  await open(page, "/pin/new");
  await page.setInputFiles('input[type="file"]', [
    { name: "cover.png", mimeType: "image/png", buffer: TINY_PNG },
    { name: "clip.mp4", mimeType: "video/mp4", buffer: CLIP },
  ]);
  await expect(page.getByText("2 слайда — листать свайпом или точками")).toBeVisible();
  // длительность приезжает из метаданных файла: без неё форма публиковала бы
  // пин, ещё не зная пропорций второго слайда
  await expect(page.getByText("0:01")).toBeVisible();
  await page.getByPlaceholder("Название").fill("Слайд-шоу с видео");
  await page.getByRole("button", { name: "Отправить на проверку" }).click();
  await expect(page).toHaveURL(/\/pin\/up-[a-f0-9]{32}$/);
  const pinId = page.url().split("/").pop() as string;

  // Отложенная публикация: пока идут шаги модерации, пин виден только
  // владельцу. Дожидаемся публичного статуса, чтобы проверять именно ту
  // страницу, которую увидит мессенджер и краулер.
  await expect
    .poll(
      async () => {
        const res = await page.request.get(`/api/pin/${pinId}`);
        return res.ok() ? ((await res.json()).status ?? "") : "";
      },
      { timeout: 30_000 },
    )
    .toBe("published");

  // Мессенджеру нужна картинка: обложкой видеопина остаётся постер или первый
  // слайд, но никогда не сам .mp4 — боты его не показывают.
  const html = await (await page.request.get(`/pin/${pinId}`)).text();
  const og = html.match(/property="og:image" content="([^"]+)"/)?.[1] ?? "";
  expect(og, "og:image видеопина пропал").toMatch(/\.png$/);
  expect(og).not.toMatch(/\.mp4/);

  // Страница пина: перемотка и звук принадлежат человеку, открывшему работу.
  await open(page, `/pin/${pinId}`);
  // первый group на странице — сам пин; ниже лежит сетка «похожие пины», и
  // один из них — этот же пин по категории, поэтому .first(), а не unique
  const carousel = page.getByRole("group", { name: "Слайды: Слайд-шоу с видео" }).first();
  await expect(carousel).toBeVisible();
  const video = carousel.locator("video");
  await expect(video).toHaveCount(1);
  await expect(video).toHaveAttribute("src", /\/api\/uploads\/[a-f0-9]{32}\.mp4/);
  await expect(video).toHaveJSProperty("controls", true);

  // Постер снят сервером и раздаётся как картинка с диапазонами — то же самое
  // плеер попросит у самого видео, и без Range перемотка не работает.
  const poster = await video.getAttribute("poster");
  expect(poster, "у видео нет постера — витрине нечего показывать до нажатия").toMatch(
    /\/api\/uploads\/[a-f0-9]{32}\.jpg/,
  );
  const posterResponse = await page.request.get(poster as string);
  expect(posterResponse.status()).toBe(200);
  expect(posterResponse.headers()["content-type"]).toBe("image/jpeg");
  const sliced = await page.request.get(poster as string, { headers: { Range: "bytes=0-99" } });
  expect(sliced.status()).toBe(206);
  expect(sliced.headers()["content-range"]).toMatch(/^bytes 0-99\/\d+$/);

  // И ещё раз про серверный HTML, но уже по настоящим адресам: краулер и
  // донашиватель не исполняют JS, и если носителей в их ответе нет — для них
  // страница пина с видео пустая.
  const markup = await (await page.request.get(`/pin/${pinId}`)).text();
  expect(markup, "в серверном HTML нет постера").toContain(poster as string);
  expect(markup, "в серверном HTML нет файла видео").toContain(
    (await video.getAttribute("src")) as string,
  );

  await page.getByRole("button", { name: "Следующий слайд" }).click();
  await expect(page.getByText("2/2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Следующий слайд" })).toBeDisabled();
  await expect(carousel.getByRole("button", { name: "Слайд 2 из 2" })).toHaveAttribute(
    "aria-current",
    "true",
  );

  // Точка — тоже управление: листать должны и те, кто не попал по стрелке.
  await carousel.getByRole("button", { name: "Слайд 1 из 2" }).click();
  await expect(page.getByText("1/2")).toBeVisible();

  // Клавиатура: карусель в фокусе, стрелки работают без мыши.
  await carousel.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText("2/2")).toBeVisible();

  // Карточка в ленте: тихо и по кругу, и высота ячейки не двигается от того,
  // что второй слайд другой пропорции — иначе masonry перетекает на листании.
  await open(page, "/");
  const card = page.getByRole("group", { name: "Слайды: Слайд-шоу с видео" }).first();
  await expect(card).toBeVisible();
  const cardVideo = card.locator("video");
  await expect(cardVideo).toHaveJSProperty("muted", true);
  await expect(cardVideo).toHaveJSProperty("controls", false);
  // бейдж с длительностью появляется только если durationMs приехал с сервера
  // (ffprobe), а не из браузера: на карточке другого источника числа нет
  await expect(card.getByText("0:01")).toBeVisible();
  const before = await card.boundingBox();
  await card.getByRole("button", { name: "Слайд 2 из 2" }).click();
  // Индекс активного слайда обновляется по scroll-событию (rAF-троттлинг), и
  // до него соседний слайд остаётся inert — кнопки в нём не кликаются. Ждём
  // смену aria-current, иначе следующий клик по «Остановить видео» упирается
  // в inert-слайд и падает по таймауту.
  await expect(card.getByRole("button", { name: "Слайд 2 из 2" })).toHaveAttribute(
    "aria-current",
    "true",
  );
  const after = await card.boundingBox();
  // Hover-увеличение карточки меняет и ширину, и высоту — сравниваем пропорцию:
  // обложка 1×1 задала квадрат, и второй слайд другой пропорции её не двигает.
  expect((after?.width ?? 0) / (after?.height ?? 1)).toBeCloseTo(
    (before?.width ?? 0) / (before?.height ?? 1),
    2,
  );
  // и сам ролик влезает в ту же ячейку: сетка на листании не перетекает
  const videoBox = await cardVideo.boundingBox();
  expect(videoBox?.height ?? 0).toBeCloseTo(after?.height ?? 0, -1);

  // Пауза — отдельная кнопка. Тап по ролику уводит на страницу пина, потому
  // что карточка целиком является ссылкой: два жеста в одном месте жить не
  // должны, иначе «остановить видео» оказывается «открыть пин».
  await card.getByRole("button", { name: "Остановить видео" }).click();
  await expect(cardVideo).toHaveJSProperty("paused", true);
  await expect(card.getByRole("button", { name: "Воспроизвести видео" })).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  await card.getByRole("button", { name: "Воспроизвести видео" }).click();
  await expect(cardVideo).toHaveJSProperty("paused", false);

  await cardVideo.click();
  await expect(page).toHaveURL(new RegExp(`/pin/${pinId}`));
});

// ── безопасность аккаунта ───────────────────────────────────────────────

test("запрос сброса пароля не раскрывает, есть ли такой аккаунт", async ({ page }) => {
  await open(page, "/login");
  await page.getByRole("link", { name: "Забыли пароль?" }).click();
  await expect(page).toHaveURL("/forgot-password");
  await page.getByRole("textbox", { name: "Email" }).last().fill(`nobody-${stamp}@example.test`);
  await page.getByRole("button", { name: "Отправить ссылку" }).click();
  // Ответ одинаковый для любого адреса — по нему нельзя перечислять аккаунты.
  await expect(page.getByText(/Если такой адрес зарегистрирован/)).toBeVisible();
});

test("удаление аккаунта требует пароль и не срабатывает без него", async ({ page }) => {
  const email = `delete-${stamp}@example.test`;
  const registered = await page.request.post("/api/auth/register", {
    data: { email, password: TEST_PASSWORD, consent: true, display_name: "Удаляемый" },
  });
  expect(registered.ok()).toBe(true);
  // регистрация больше не выдаёт сессию: пользователь появляется в ответе
  // только после кода из письма
  const verified = await page.request.post("/api/auth/verify-email", {
    data: { email, code: await emailCode(page, email) },
  });
  expect(verified.ok()).toBe(true);

  // Удаление аккаунта живёт в настройках (/settings), профиль ведёт туда
  // ссылкой «Настройки аккаунта».
  await open(page, "/settings");
  await page.getByRole("button", { name: "Удалить аккаунт" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();

  await dialog.locator('input[type="password"]').fill("not-my-password");
  await dialog.getByRole("button", { name: "Удалить аккаунт" }).click();
  await expect(dialog.getByText("Неверный пароль.")).toBeVisible();
  // аккаунт на месте: угнанная кука не может стереть данные без пароля
  expect((await page.request.get("/api/auth/me")).status()).toBe(200);

  await dialog.locator('input[type="password"]').fill(TEST_PASSWORD);
  await dialog.getByRole("button", { name: "Удалить аккаунт" }).click();
  await expect(page).toHaveURL("/");
  expect((await page.request.get("/api/auth/me")).status()).toBe(401);
});

test("настройки уведомлений выключают тип и переживают перезагрузку", async ({ page }) => {
  const email = `settings-${stamp}@example.test`;
  const registered = await page.request.post("/api/auth/register", {
    data: { email, password: "secret12345", consent: true, display_name: "Настройки" },
  });
  expect(registered.ok()).toBe(true);
  await page.request.post("/api/auth/verify-email", {
    data: { email, code: await emailCode(page, email) },
  });

  await open(page, "/settings");
  await expect(page.getByRole("heading", { name: "Настройки" })).toBeVisible();

  // По умолчанию «Лайки пинов» включены
  const likeSwitch = page.getByRole("switch", { name: "Лайки пинов" });
  await expect(likeSwitch).toHaveAttribute("aria-checked", "true");

  // Выключаем и ждём, пока сервер подтвердит: переключатель обновляется
  // оптимистично, поэтому читать состояние сразу — гонка с записью.
  await likeSwitch.click();
  await expect(likeSwitch).toHaveAttribute("aria-checked", "false");
  await expect
    .poll(async () => {
      const res = await page.request.get("/api/notifications/prefs");
      return (await res.json()).prefs.like;
    })
    .toBe(false);

  // Перезагрузка: состояние приходит с сервера, а не из памяти компонента
  await open(page, "/settings");
  await expect(page.getByRole("switch", { name: "Лайки пинов" })).toHaveAttribute(
    "aria-checked",
    "false",
  );
});

test("выгрузка данных скачивается файлом с своими данными", async ({ page }) => {
  const email = `export-${stamp}@example.test`;
  const registered = await page.request.post("/api/auth/register", {
    data: { email, password: "secret12345", consent: true, display_name: "Экспорт" },
  });
  expect(registered.ok()).toBe(true);
  await page.request.post("/api/auth/verify-email", {
    data: { email, code: await emailCode(page, email) },
  });

  // Не через кнопку: браузерное скачивание в headless проверять неудобно, а
  // контракт эндпоинта — вложение и содержимое — проверяется напрямую.
  const res = await page.request.get("/api/auth/export");
  expect(res.ok()).toBe(true);
  expect(res.headers()["content-disposition"]).toContain("attachment");

  const body = await res.json();
  expect(body.exportVersion).toBeGreaterThanOrEqual(1);
  expect(body.profile.email).toBe(email);
  // Секретов аутентификации в файле нет
  expect(body.profile.password).toBeUndefined();
  expect(body.profile.password_hash).toBeUndefined();
});

test("сохранить по ссылке: меню «+», форма и честная ошибка nopin", async ({ page }) => {
  const email = `saveurl-${stamp}@example.test`;
  const registered = await page.request.post("/api/auth/register", {
    data: { email, password: TEST_PASSWORD, consent: true, display_name: "Ссылка Смоук" },
  });
  expect(registered.ok()).toBe(true);
  const verified = await page.request.post("/api/auth/verify-email", {
    data: { email, code: await emailCode(page, email) },
  });
  expect(verified.ok()).toBe(true);

  const pinId = `up-${"b".repeat(32)}`;
  let sent: Record<string, unknown> | null = null;
  const fakePin = {
    id: pinId,
    title: "Пин со страницы",
    description: "Описание",
    category: "Интерьер",
    tags: [],
    author: "Ссылка Смоук",
    authorAvatar: null,
    userId: "test-user",
    width: 800,
    height: 1000,
    seed: pinId,
    likes: 0,
    saves: 0,
    sourceUrl: "https://upload.wikimedia.org/a.png",
    pageUrl: "https://blog.test/page",
    provider: "blog.test",
    license: "cc by 4.0",
    licenseUrl: "https://creativecommons.org/licenses/by/4.0/",
    status: "published",
    publishedAt: 1,
    slides: [],
  };
  await page.route("**/api/pins/from-url", async (route) => {
    sent = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ pin: fakePin, duplicate: false }),
    });
  });

  await open(page, "/");
  await page.getByRole("button", { name: "Создать пин" }).click();
  await expect(page.getByRole("menuitem", { name: "Загрузить файл" })).toBeVisible();
  await page.getByRole("menuitem", { name: "Сохранить по ссылке" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Ссылка на страницу").fill("https://blog.test/page");
  await dialog.getByRole("button", { name: "Сохранить" }).click();
  await expect(page).toHaveURL(`/pin/${pinId}`);
  expect(sent).toMatchObject({
    page_url: "https://blog.test/page",
    category: "Интерьер",
    width: 0,
    height: 0,
  });

  // Сервер отказал из-за nopin: диалог остаётся открытым и объясняет причину.
  await page.unroute("**/api/pins/from-url");
  await page.route("**/api/pins/from-url", (route) =>
    route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({ detail: "nopin" }),
    }),
  );
  await open(page, "/");
  await page.getByRole("button", { name: "Создать пин" }).click();
  await page.getByRole("menuitem", { name: "Сохранить по ссылке" }).click();
  const blocked = page.getByRole("dialog");
  await blocked.getByLabel("Ссылка на страницу").fill("https://blog.test/nopin");
  await blocked.getByRole("button", { name: "Сохранить" }).click();
  await expect(blocked.getByRole("alert")).toContainText("nopin");
  await expect(blocked).toBeVisible();
});

