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

import httpx

from . import local_embed, uploads
from .cache import CACHE_DIR, cached
from .sslctx import shared_ssl_context

STORE_PATH = CACHE_DIR / "vectors.json"
# Сид для переноса между машинами: коммитится в git, содержит только пины с
# внешними URL (их картинки доступны в любом клоне). Локальный индекс, если
# он есть и совместим, всегда важнее сида.
SEED_PATH = Path(__file__).resolve().parent.parent / "shared" / "vectors.seed.json"
# 3 — как в Node-версии: до этого было 2, и индекс, собранный Python-джобой,
# Node выбрасывал как «другой модели».
STORE_VERSION = 3
BATCH = 32
TIMEOUT_S = 30.0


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


# --- векторное хранилище (.cache/vectors.json, общий с Node-версией) ---

class VectorStore:
    """Индекс пинов. Один пин может лежать двумя записями: текст и картинка."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.model: str = ""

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
        self.model = ""
        local = self._read(STORE_PATH)
        if local is not None and local.get("items"):
            self.items = local["items"]
            self.model = embed_model()
            return
        seed = self._read(SEED_PATH)
        if seed is not None and seed.get("items"):
            self.items = seed["items"]
            self.model = embed_model()

    def save(self) -> None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        STORE_PATH.write_text(
            json.dumps(
                {
                    "version": STORE_VERSION,
                    "model": embed_model(),
                    "dim": embed_dimensions(),
                    "items": self.items,
                }
            ),
            encoding="utf-8",
        )

    def upsert(self, pin: dict, vector: list[float], kind: str = "text") -> None:
        self.items = [
            it for it in self.items
            if not (it["pin"].get("id") == pin.get("id") and it.get("kind", "text") == kind)
        ]
        self.items.append({"pin": pin, "vector": vector, "kind": kind})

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

    def top_k(
        self, vector: list[float], k: int, exclude_id: str | None = None
    ) -> list[tuple[str, float]]:
        """k ближайших пинов по косинусу: [(pin_id, score)] по убыванию.

        Полная сортировка не нужна — хватает k лучших, как в Node-версии
        (src/lib/server/vector-store.ts, partialTopK).
        """
        scored: list[tuple[float, str]] = []
        for it in self.items:
            pin_id = it["pin"].get("id")
            if not pin_id or pin_id == exclude_id:
                continue
            other = it.get("vector")
            if not other:
                continue
            scored.append((_cosine(vector, other), pin_id))
        scored.sort(key=lambda pair: -pair[0])
        # один пин может быть и текстом, и картинкой — оставляем лучшую оценку
        best: dict[str, float] = {}
        for score, pin_id in scored:
            if pin_id not in best or score > best[pin_id]:
                best[pin_id] = score
        top = sorted(best.items(), key=lambda kv: -kv[1])[:k]
        return [(pin_id, score) for pin_id, score in top]


def _cosine(a: list[float], b: list[float]) -> float:
    """Косинус двух векторов. Нулевой знаменатель — сходства нет (0.0)."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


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
