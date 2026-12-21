# -*- coding: utf-8 -*-
"""Векторы пинов: локальный ruCLIP (backend/local_embed) или внешний шлюз.

Бэкенд выбирается `EMBED_BACKEND`:

* `local` (по умолчанию) — ruCLIP ViT-B/32-224 на CPU, ни ключа, ни сети;
* `api` — прежний путь через routerai.ru (нужен EMBED_API_KEY).

Если backend=local, а весов нет, но ключ задан — молча уходим в `api`, чтобы
сайт не остался без поиска из-за незакачанных 150 МБ. Если нет ни того, ни
другого — `embeddings_enabled()` = False и векторный поиск мягко выключается
(как раньше без ключа).

Конфиг обязан совпадать с Node-версией (src/lib/server/providers/embeddings.ts):
векторы разных моделей несовместимы для косинуса, хранилище различает их по
model/dim. Env читается лениво — server.load_dotenv подгружает .env.local
уже после импортов.
"""

import asyncio
import json
import os
from pathlib import Path
from urllib.parse import quote

import httpx

from . import local_embed, uploads
from .cache import CACHE_DIR, cached
from .sslctx import shared_ssl_context

STORE_PATH = CACHE_DIR / "vectors.json"
# Сид для переноса между машинами: коммитится в git, содержит только пины с
# внешними URL (их картинки доступны в любом клоне). Локальный индекс, если
# он есть и совместим, всегда важнее сида.
SEED_PATH = Path(__file__).resolve().parent.parent / "shared" / "vectors.seed.json"
# 4 — центрирование векторов (add_centering). Версия выросла намеренно:
# нецентрированные векторы с центрированным запросом несравнимы. 3 было в
# Node-версии, 2 — здесь; рассинхрон ловился как «индекс другой модели».
STORE_VERSION = 4
BATCH = 32
TIMEOUT_S = 30.0

# Единый текст пина для эмбеддинга: заголовок, теги, короткое описание, категория.
# Одинаковый порядок и обрезка во всех путях (загрузка, индекс, запрос «похожих»)
# — иначе один и тот же пин получает разные векторы и плохо находит соседей.
TAG_LIMIT = 5
DESCRIPTION_LIMIT = 120


def pin_text(pin: dict) -> str:
    parts = [pin.get("title") or "", *[str(t) for t in (pin.get("tags") or [])][:TAG_LIMIT]]
    description = (pin.get("description") or "").strip()
    if description:
        parts.append(description[:DESCRIPTION_LIMIT])
    parts.append(pin.get("category") or "")
    return ". ".join(part for part in parts if part)


# --- выбор бэкенда ---

def embed_backend() -> str:
    """`local` или `api`. Без явной настройки — local, если есть веса."""
    choice = (os.environ.get("EMBED_BACKEND") or "").strip().lower()
    if choice in ("api", "routerai", "remote"):
        return "api"
    if choice in ("local", "ruclip", "none"):
        return "local"
    if local_embed.enabled():
        return "local"
    return "api" if embed_api_key() else "local"


def embed_base_url() -> str:
    return (
        os.environ.get("EMBED_BASE_URL")
        or os.environ.get("VOYAGE_BASE_URL")
        or "https://routerai.ru/api/v1"
    )


def embed_api_model() -> str:
    return os.environ.get("EMBED_MODEL", "cohere/embed-5-fast")


def embed_api_dimensions() -> int:
    return int(os.environ.get("EMBED_DIMENSIONS", "1024"))


def embed_model() -> str:
    """Имя модели — оно же часть ключа хранилища векторов.

    У локальной модели имя включает рантайм (local-ruclip-b32-int8): int8 и
    fp32 дают слегка разные числа, и смешивать их в одном индексе нельзя.
    EMBED_MODEL перекрывает имя — сторона Node читает ту же переменную, так
    что имя остаётся одним на оба процесса.
    """
    if embed_backend() == "local":
        return os.environ.get("EMBED_MODEL") or local_embed.model_name()
    return embed_api_model()


def embed_dimensions() -> int:
    if embed_backend() == "local":
        return local_embed.dim()
    return embed_api_dimensions()


def embed_api_key() -> str:
    return os.environ.get("EMBED_API_KEY") or os.environ.get("VOYAGE_API_KEY", "")


def embeddings_enabled() -> bool:
    if embed_backend() == "local":
        return local_embed.enabled()
    return bool(embed_api_key())


def embeddings_status() -> dict:
    """Для админки: что именно сейчас считает векторы."""
    backend = embed_backend()
    info = {
        "backend": backend,
        "enabled": embeddings_enabled(),
        "model": embed_model() if embeddings_enabled() else None,
        "dimensions": embed_dimensions() if embeddings_enabled() else None,
    }
    if backend == "local":
        local = local_embed.status()
        info["runtime"] = local.get("runtime")
        info["loaded"] = local.get("loaded", False)
        info["folder"] = local.get("folder")
    return info


def fnv1a(text: str) -> str:
    h = 0x811C9DC5
    for byte in text.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return base36(h)


def base36(n: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n:
        out = digits[n % 36] + out
        n //= 36
    return out or "0"


TAG_LIMIT = 5
DESCRIPTION_LIMIT = 120


def pin_text(pin: dict) -> str:
    """Единый текст пина для эмбеддинга: заголовок, теги (до 5), описание
    (до 120 символов) и категория через «. ».

    Порядок не случайный: контекст ruCLIP — 77 токенов, и всё после обрезки
    модель не видит. Заголовок и теги дают больше смысла, чем описание, а
    описание ценно только когда оно короткое. Общая функция для vectorize и
    обоих индексаторов — векторы одного пина должны считаться от одного текста.
    """
    parts = [pin.get("title") or "", *[str(t) for t in (pin.get("tags") or [])][:TAG_LIMIT]]
    description = (pin.get("description") or "").strip()
    if description:
        parts.append(description[:DESCRIPTION_LIMIT])
    parts.append(pin.get("category") or "")
    return ". ".join(part for part in parts if part)


# --- векторное хранилище (.cache/vectors.json, общий с Node-версией) ---

class VectorStore:
    """Индекс пинов. Один пин может лежать двумя записями: текст и картинка."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.model: str = ""
        # Средний вектор индекса по видам: вычитается из запроса и уже вычтен
        # из items (см. center_vectors). CLIP-пространства анизотропны, и без
        # центрирования несвязанные тексты дают 0.49 — ранжирование сплющено.
        self.means: dict[str, list[float]] = {}

    def _read(self, path: Path) -> dict | None:
        """Прочитать файл индекса, если он от той же модели и размерности."""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        same = (
            raw.get("version") == STORE_VERSION
            and raw.get("model") == embed_model()
            and raw.get("dim") == embed_dimensions()
        )
        return raw if same else None

    def load(self) -> None:
        """Локальный индекс, при его отсутствии — сид из shared/.

        Пустой локальный индекс не должен прятать сид: свежая база без пинов
        даёт 0 векторов в кэше, а поиск по фото должен показывать внешние пины
        из сида, пока ничего своего не загружено.
        """
        self.items = []
        self.means = {}
        self.model = ""
        local = self._read(STORE_PATH)
        if local is not None and local.get("items"):
            self.items = local["items"]
            self.means = local.get("means") or {}
            self.model = embed_model()
            # Старый индекс v4 без means (или с частичными means) центрируем
            # на лету: иначе пороги центрированной шкалы работают на сырых
            # векторах и выдача ломается. add_centering пропускает виды, у
            # которых среднее уже есть, и виды с <2 векторами.
            add_centering(self)
            return
        seed = self._read(SEED_PATH)
        if seed is not None and seed.get("items"):
            self.items = seed["items"]
            self.means = seed.get("means") or {}
            self.model = embed_model()
            add_centering(self)
        else:
            seed = self._read(SEED_PATH)
            if seed is not None and seed.get("items"):
                self.items = seed["items"]
                self.means = seed.get("means") or {}
                self.model = embed_model()
        # Старый v4-индекс без means (или сид без средних) центрируем в памяти:
        # add_centering идемпотентна — виды с уже готовым средним и виды с <2
        # векторами она пропускает, а повторно среднее не вычитает.
        if self.items:
            add_centering(self)

    def save(self) -> None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "version": STORE_VERSION,
                "model": embed_model(),
                "dim": embed_dimensions(),
                "means": self.means,
                "items": self.items,
            },
            # компактно и с 4 знаками на компоненту вектора: файл втрое
            # меньше, а косинус меняется в 6-м знаке - ниже шума int8
            separators=(",", ":"),
            default=_compact_item,
        )
        # Атомарная замена: Node читает этот же файл и не должен увидеть
        # полузаписанный JSON, пока идёт сохранение после нового пина.
        tmp = STORE_PATH.with_name(f"{STORE_PATH.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, STORE_PATH)
        finally:
            tmp.unlink(missing_ok=True)

    def upsert(self, pin: dict, vector: list[float], kind: str = "text") -> None:
        # Индекс уже центрирован (среднее вида известно) — новый вектор
        # обязан жить в том же пространстве, поэтому центрируем его тем же
        # средним. Без этого дописанный при обработке пина сырой вектор
        # сравнивался бы с центрированным запросом по чужой шкале.
        mean = self.means.get(kind)
        if mean:
            vector = center_vector(vector, mean)
        self.items = [
            it for it in self.items
            if not (it["pin"].get("id") == pin.get("id") and it.get("kind", "text") == kind)
        ]
        self.items.append({"pin": pin, "vector": vector, "kind": kind})
        # Если средств для вида ещё нет, но векторов уже ≥2 — считаем среднее
        # и центрируем вид целиком; последующие upsert'ы центрируются по нему.
        if not self.means.get(kind):
            add_centering(self)
        # Появился второй вектор вида — среднее ещё не посчитано: центрируем
        # вид сейчас. Дальше upsert будет центрировать новые векторы этим же
        # средним, а add_centering перестанет трогать вид (means уже есть).
        if not self.means.get(kind):
            add_centering(self)

    def vectors_of(self, pin_id: str) -> dict[str, list[float]]:
        """Все доступные векторы пина по видам: text и/или image."""
        out: dict[str, list[float]] = {}
        for it in self.items:
            if it["pin"].get("id") == pin_id and it.get("vector"):
                out[it.get("kind", "text")] = it["vector"]
        return out

    def update_pin(self, pin: dict) -> bool:
        """Обновить снимок карточки пина в индексе, не трогая векторы.

        Векторизация идёт до публикации (статус processing), а поиск по фото
        отдаёт карточку прямо из индекса — после вердикта снимок обязан
        догнать живой статус. False, если пина в индексе нет."""
        changed = False
        for it in self.items:
            if it["pin"].get("id") == pin.get("id"):
                it["pin"] = pin
                changed = True
        return changed

    def remove(self, pin_id: str) -> None:
        self.items = [it for it in self.items if it["pin"].get("id") != pin_id]

    def vector_of(self, pin_id: str, kind: str | None = None) -> list[float] | None:
        """Вектор пина. По умолчанию любой: текстовый и картинный оба годятся
        для «похожих», порядок — как в индексе."""
        fallback = None
        for it in self.items:
            if it["pin"].get("id") != pin_id:
                continue
            if kind is None or it.get("kind", "text") == kind:
                return it.get("vector")
            fallback = fallback or it.get("vector")
        return fallback

    def count(self, kind: str | None = None) -> int:
        if kind is None:
            return len(self.items)
        return sum(1 for it in self.items if it.get("kind", "text") == kind)

    def kind_of(self, pin_id: str) -> str | None:
        """Вид первого вектора пина в индексе (text или image)."""
        for it in self.items:
            if it["pin"].get("id") == pin_id:
                return it.get("kind", "text")
        return None

    def top_k_kind(
        self,
        vector: list[float],
        k: int,
        kind: str,
        exclude_id: str | None = None,
    ) -> list[tuple[str, float]]:
        """k ближайших пинов только указанного вида (text или image).

        Нужен, чтобы сравнивать запрос с векторами той же шкалы: text-запрос
        с text-векторами (центрированы mean.text), картинка — с image, а
        кросс-пару считать отдельным проходом со своим порогом.
        """
        scored: list[tuple[float, str]] = []
        for it in self.items:
            if it.get("kind", "text") != kind:
                continue
            pin_id = it["pin"].get("id")
            if not pin_id or pin_id == exclude_id:
                continue
            other = it.get("vector")
            if not other:
                continue
            scored.append((_cosine(vector, other), pin_id))
        scored.sort(key=lambda row: -row[0])
        best: dict[str, float] = {}
        for score, pin_id in scored:
            if pin_id not in best or score > best[pin_id]:
                best[pin_id] = score
        top = sorted(best.items(), key=lambda kv: -kv[1])[:k]
        return [(pin_id, score) for pin_id, score in top]

    def top_k(
        self,
        vector: list[float],
        k: int,
        exclude_id: str | None = None,
        with_kind: bool = False,
    ) -> list:
        """k ближайших пинов по косинусу: [(pin_id, score[, kind])] по убыванию.

        Полная сортировка не нужна — хватает k лучших, как в Node-версии
        (src/lib/server/vector-store.ts, partialTopK). Вид отдаётся по запросу:
        у «текст ↔ картинка» своя шкала, и порог выбирается по нему.
        """
        scored: list[tuple[float, str, str]] = []
        for it in self.items:
            pin_id = it["pin"].get("id")
            if not pin_id or pin_id == exclude_id:
                continue
            other = it.get("vector")
            if not other:
                continue
            scored.append((_cosine(vector, other), pin_id, it.get("kind", "text")))
        scored.sort(key=lambda row: -row[0])
        # один пин может быть и текстом, и картинкой — оставляем лучшую оценку
        best: dict[str, tuple[float, str]] = {}
        for score, pin_id, kind in scored:
            if pin_id not in best or score > best[pin_id][0]:
                best[pin_id] = (score, kind)
        top = sorted(best.items(), key=lambda kv: -kv[1][0])[:k]
        if with_kind:
            return [(pin_id, score, kind) for pin_id, (score, kind) in top]
        return [(pin_id, score) for pin_id, (score, _kind) in top]


def _compact_item(item: dict) -> dict:
    """Компактная запись item индекса: вектор с 4 знаками после запятой.

    json.dumps не умеет округлять числа, поэтому item проходит здесь. 4 знака
    = точность 1e-4 на компоненте, косинус меняется в 6-м знаке: шум
    int8-квантизации на порядки больше, на выдаче это не видно.
    """
    vector = item.get("vector")
    if isinstance(vector, list):
        item = {**item, "vector": [round(float(v), 4) for v in vector]}
    return item


def center_vector(vector: list[float], mean: list[float] | None) -> list[float]:
    """Вычесть средний вектор индекса и заново отнормировать.

    «Беление на один вектор»: у CLIP-эмбеддингов есть общее смещение, из-за
    которого косинус несвязанных текстов ~0.5, а разница между хорошим и
    случайным совпадением — сотые. Центрирование растягивает эту разницу в
    разы и ничего не стоит: 512 вычитаний на вектор.
    """
    if not mean or len(mean) != len(vector):
        return vector
    shifted = [a - b for a, b in zip(vector, mean)]
    norm = sum(v * v for v in shifted) ** 0.5
    return [v / norm for v in shifted] if norm else shifted


def add_centering(store: "VectorStore") -> None:
    """Центрировать весь индекс по видам и запомнить средние в хранилище.

    Вызывается индексатором после наполнения: дальше и Node, и Python
    сравнивают уже центрированные векторы, а запрос центрируют тем же
    средним (по виду запроса).
    """
    for kind in ("text", "image"):
        # Среднее вида уже посчитано — значит, векторы этого вида
        # центрированы (новые центрирует upsert). Повторный вызов, например
        # инкрементальный индекс без --reset, вычел бы среднее второй раз и
        # испортил пространство: сырые векторы уже не восстановить.
        if store.means.get(kind):
            continue
        rows = [it for it in store.items if it.get("kind", "text") == kind and it.get("vector")]
        # Меньше двух векторов — центрировать нечего: среднее из одного элемента
        # равно самому элементу, и после вычитания остаётся ноль.
        if len(rows) < 2:
            store.means.pop(kind, None)
            continue
        dim = len(rows[0]["vector"])
        mean = [0.0] * dim
        for it in rows:
            for i, value in enumerate(it["vector"]):
                mean[i] += value
        mean = [value / len(rows) for value in mean]
        store.means[kind] = mean
        for it in rows:
            it["vector"] = center_vector(it["vector"], mean)


def cosine(a: list[float], b: list[float]) -> float:
    """Косинус двух векторов. Нулевой знаменатель — сходства нет (0.0)."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


_cosine = cosine


store = VectorStore()


# --- эмбеддинги ---
#
# ruCLIP считает текст и картинку в одном пространстве сам, на CPU. Модель
# синхронная и на 6 потоках держит батч из 32 текстов за десятки миллисекунд,
# поэтому в event loop её не пускаем: asyncio.to_thread на каждый батч.

async def embed_texts(texts: list[str]) -> list[list[float]] | None:
    if not embeddings_enabled():
        return None
    model, dimensions = embed_model(), embed_dimensions()
    out: list[list[float] | None] = [None] * len(texts)

    for i in range(0, len(texts), BATCH):
        batch = texts[i : i + BATCH]
        # модель и размерность в ключе кэша: при смене модели старые
        # векторы из кэша не должны возвращаться
        key = f"emb-batch:{model}:{dimensions}:{fnv1a(chr(0).join(batch))}"

        async def call(batch=batch):
            if embed_backend() == "local":
                vectors = await asyncio.to_thread(local_embed.embed_texts, batch)
                return [list(v) for v in vectors]
            return await _api_embed(batch, model, dimensions)

        vectors = await cached(key, call)
        for j in range(len(batch)):
            out[i + j] = vectors[j]
    return out  # type: ignore[return-value]


async def _api_embed(batch: list[str], model: str, dimensions: int) -> list[list[float]]:
    """Прежний путь через OpenAI-совместимый шлюз (только EMBED_BACKEND=api)."""
    async with httpx.AsyncClient(verify=shared_ssl_context(), timeout=TIMEOUT_S) as client:

        async def do_request(with_dimensions: bool):
            body: dict = {"model": model, "input": batch, "encoding_format": "float"}
            if with_dimensions:
                body["dimensions"] = dimensions
            return await client.post(
                f"{embed_base_url()}/embeddings",
                headers={"Authorization": f"Bearer {embed_api_key()}"},
                json=body,
            )

        res = await do_request(True)
        if res.status_code == 400:
            # провайдер не знает dimensions — Matryoshka-трюк: режем сами
            res = await do_request(False)
        res.raise_for_status()
        data = res.json()
        return [d["embedding"][:dimensions] for d in data["data"]]


async def embed_images(images: list[bytes]) -> list[list[float]]:
    """Векторы картинок. Локально — vision-башня ruCLIP напрямую.

    Внешний шлюз картинок не умеет (см. providers/embeddings-wire.mjs), поэтому
    в режиме api список пустой: фото-поиск там живёт на описаниях.
    """
    if not images or not embeddings_enabled() or embed_backend() != "local":
        return []
    return [list(v) for v in await asyncio.to_thread(local_embed.embed_images, images)]


async def embed_image(data: bytes) -> list[float] | None:
    vectors = await embed_images([data])
    return vectors[0] if vectors else None


def pin_image_bytes(pin: dict) -> bytes | None:
    """Байты картинки пина, если она хранится у нас (внешние ссылки не трогаем)."""
    source = pin.get("sourceUrl") or ""
    if not source.startswith("/api/uploads/"):
        return None
    path = uploads.location(uploads.basename(source))
    try:
        return path.read_bytes()
    except OSError:
        return None


# --- доиндексация карточек из ленты (внешние пины) ---
# Загруженные пины попадают в индекс из таблицы pins (index_vectors.py и
# vectorize при публикации). Внешние (ov-…, wh-…, wpp-…, музеи…) в БД не живут
# вовсе — их карточки знает только Node-лента, поэтому бэкенд доиндексирует их
# по внутреннему запросу /api/embeddings/index-pins: текст одним батчем,
# картинку — через прокси сайта /api/img. Тогда лайк/сохранение любого пина из
# ленты даёт вектор вкуса, а «похожие» находят соседей и для внешних пинов.
_INDEX_LOCK = asyncio.Lock()
MAX_FETCH_IMAGE_BYTES = 8 * 1024 * 1024
FETCH_IMAGE_TIMEOUT_S = 10.0


async def fetch_pin_image(pin: dict) -> bytes | None:
    """Байты картинки пина: свои — с диска, внешние — через прокси сайта."""
    data = pin_image_bytes(pin)
    if data:
        return data
    source = pin.get("sourceUrl") or ""
    if not source.startswith(("http://", "https://")):
        return None
    site = os.environ.get("PINLY_SITE_URL", "http://127.0.0.1:3000").rstrip("/")
    url = f"{site}/api/img?u={quote(source, safe='')}"
    try:
        async with httpx.AsyncClient(timeout=FETCH_IMAGE_TIMEOUT_S) as client:
            res = await client.get(url)
        if res.status_code != 200:
            return None
        body = res.content
        if not body or len(body) > MAX_FETCH_IMAGE_BYTES:
            return None
        return body
    except httpx.HTTPError:
        return None


async def index_pins(pins: list[dict]) -> dict:
    """Доиндексировать карточки пинов в хранилище (идемпотентно).

    Пин с уже готовым вектором вида пропускается. Перед записью хранилище
    перечитывается с диска: CLI- или Node-индексатор могли обновить файл, пока
    бэкенд держал в памяти старую копию, и save() затёр бы их работу.
    """
    dedup: dict[str, dict] = {}
    for pin in pins:
        if isinstance(pin, dict) and pin.get("id"):
            dedup.setdefault(str(pin["id"]), pin)
    todo = list(dedup.values())
    if not todo or not embeddings_enabled():
        return {"text": 0, "image": 0}

    async with _INDEX_LOCK:
        store.load()
        kinds: dict[str, set[str]] = {}
        for it in store.items:
            pid = it["pin"].get("id")
            if pid:
                kinds.setdefault(pid, set()).add(it.get("kind", "text"))

        text_todo = [p for p in todo if "text" not in kinds.get(p["id"], set())]
        text_done = 0
        if text_todo:
            vectors = await embed_texts([pin_text(p) for p in text_todo])
            for pin, vec in zip(text_todo, vectors or []):
                if vec:
                    store.upsert(pin, vec, "text")
                    text_done += 1
            if text_done:
                store.save()  # текст сохраняем сразу: вкус уже работает

        image_todo = [p for p in todo if "image" not in kinds.get(p["id"], set())]
        image_done = 0
        for pin in image_todo:
            data = await fetch_pin_image(pin)
            if not data:
                continue
            try:
                vec = await embed_image(data)
            except Exception:  # noqa: BLE001 — битый файл не должен рвать пачку
                vec = None
            if vec:
                store.upsert(pin, vec, "image")
                image_done += 1
        if image_done:
            store.save()
        return {"text": text_done, "image": image_done}
