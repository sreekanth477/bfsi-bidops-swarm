"""Embedded Qdrant hybrid (dense + BM25/IDF sparse RRF) store for the BFSI knowledge base.

Implements the WS1 KBStore contract defined in ``backend/contracts.md``:
- Named dense vector ``"dense"`` (384-d Cosine) via FastEmbed ``BAAI/bge-small-en-v1.5``
  or deterministic signed feature-hashing fallback (``EMBEDDINGS=hash`` or offline).
- Named sparse vector ``"keyword"`` with ``models.Modifier.IDF`` (BM25-style TF saturation
  over ``zlib.crc32`` hashed alphanumeric and dotted/hyphenated banking tokens).
- Automatic fallback to in-memory Qdrant + re-index when ``QDRANT_PATH`` is locked by
  another process or client instance.
"""

from __future__ import annotations

import atexit
import hashlib
import logging
import math
import os
import re
import threading
import uuid
import weakref
import zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

logger = logging.getLogger(__name__)

REPO_ROOT: Path = Path(__file__).resolve().parents[1]

DEFAULT_QDRANT_PATH = "./.qdrant_local"
DEFAULT_KB_DIR = "./knowledge_base"
DEFAULT_COLLECTION = "bfsi_reference_arch"
DEFAULT_EMBEDDINGS = "fastembed"
FASTEMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"

DENSE_DIM = 384
SPARSE_BUCKETS = 1 << 20  # 1,048,576 hash buckets for sparse keyword indices

_FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_H2_SPLIT_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

# Technical compound tokens (e.g. pacs.008, camt.053, tf-005, ap-south-1, fiu-ind)
_DOTTED_TOKEN_RE = re.compile(r"\b[a-z0-9]+(?:\.[a-z0-9]+)+\b")
_HYPHEN_TOKEN_RE = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b")
_PLAIN_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "about",
        "above",
        "across",
        "after",
        "against",
        "all",
        "along",
        "also",
        "among",
        "and",
        "any",
        "are",
        "around",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "can",
        "could",
        "did",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "either",
        "every",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "here",
        "how",
        "into",
        "its",
        "itself",
        "just",
        "may",
        "might",
        "more",
        "most",
        "must",
        "neither",
        "nor",
        "not",
        "now",
        "off",
        "once",
        "only",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "shall",
        "should",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "too",
        "under",
        "until",
        "upon",
        "very",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "within",
        "without",
        "would",
        "your",
    }
)

_FASTEMBED_LOCK = threading.Lock()
_FASTEMBED_CACHE: dict[str, Any] = {}


@dataclass(frozen=True)
class _ParsedChunk:
    point_id: str
    chunk_id: str
    source: str
    domain: str
    section: str
    text: str

    @property
    def embed_text(self) -> str:
        return f"{self.section}\n{self.text}"

    def to_payload(self) -> dict[str, str]:
        return {
            "chunk_id": self.chunk_id,
            "source": self.source,
            "domain": self.domain,
            "section": self.section,
            "text": self.text,
        }


def _slugify(value: str) -> str:
    slug = _SLUG_NON_ALNUM_RE.sub("-", value.lower()).strip("-")
    return slug or "section"


def _parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    """Extract simple YAML front matter key-values and return (meta, body)."""
    match = _FRONT_MATTER_RE.match(raw)
    if not match:
        return {}, raw
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        meta[key.strip().lower()] = val.strip().strip("\"'")
    return meta, raw[match.end() :]


def _parse_markdown_file(md_path: Path) -> list[_ParsedChunk]:
    """Split a Markdown file with YAML front matter into ``## `` section chunks."""
    raw = md_path.read_text(encoding="utf-8")
    meta, body = _parse_front_matter(raw)
    domain = meta.get("domain", "general")
    clean_body = _HTML_COMMENT_RE.sub("", body)

    matches = list(_H2_SPLIT_RE.finditer(clean_body))
    if not matches:
        text = clean_body.strip()
        if not text:
            return []
        section = meta.get("title", md_path.stem)
        chunk_id = f"{md_path.stem}#{_slugify(section)}"
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{md_path.name}#{section}"))
        return [
            _ParsedChunk(
                point_id=point_id,
                chunk_id=chunk_id,
                source=md_path.name,
                domain=domain,
                section=section,
                text=text,
            )
        ]

    chunks: list[_ParsedChunk] = []
    seen_slugs: Counter[str] = Counter()
    for idx, match in enumerate(matches):
        section = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean_body)
        section_text = clean_body[start:end].strip()
        if not section_text:
            continue

        base_slug = _slugify(section)
        seen_slugs[base_slug] += 1
        slug = base_slug if seen_slugs[base_slug] == 1 else f"{base_slug}-{seen_slugs[base_slug]}"

        chunk_id = f"{md_path.stem}#{slug}"
        point_key = (
            f"{md_path.name}#{section}"
            if seen_slugs[base_slug] == 1
            else f"{md_path.name}#{section}#{seen_slugs[base_slug]}"
        )
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, point_key))
        chunks.append(
            _ParsedChunk(
                point_id=point_id,
                chunk_id=chunk_id,
                source=md_path.name,
                domain=domain,
                section=section,
                text=section_text,
            )
        )
    return chunks


def _extract_tokens(text: str) -> tuple[list[str], list[str]]:
    """Return (compound_tokens, plain_content_tokens) from ``text``."""
    lowered = text.lower()
    compounds: list[str] = []
    compounds.extend(_DOTTED_TOKEN_RE.findall(lowered))
    for tok in _HYPHEN_TOKEN_RE.findall(lowered):
        # Skip markdown table separator artifacts like "---"
        if any(ch.isalnum() for ch in tok):
            compounds.append(tok)

    plain = [tok for tok in _PLAIN_TOKEN_RE.findall(lowered) if tok not in _STOP_WORDS]
    return compounds, plain


def _sparse_vector(text: str, *, is_query: bool = False) -> models.SparseVector:
    """Build a BM25-style TF-saturated sparse vector with sorted unique CRC32 indices."""
    compounds, plain = _extract_tokens(text)
    if not compounds and not plain:
        return models.SparseVector(indices=[], values=[])

    bucket_tf: dict[int, float] = {}
    # Compound banking identifiers (e.g. pacs.008, tf-006, fiu-ind) get an exact-match boost
    for tok in compounds:
        bucket = zlib.crc32(tok.encode("utf-8")) % SPARSE_BUCKETS
        bucket_tf[bucket] = bucket_tf.get(bucket, 0.0) + 1.5
    for tok in plain:
        bucket = zlib.crc32(tok.encode("utf-8")) % SPARSE_BUCKETS
        bucket_tf[bucket] = bucket_tf.get(bucket, 0.0) + 1.0

    k1 = 1.2
    b = 0.75
    avg_dl = 140.0
    dl = float(max(len(plain) + len(compounds), 1))

    weighted: list[tuple[int, float]] = []
    for bucket, tf in bucket_tf.items():
        if is_query:
            val = (tf * (k1 + 1.0)) / (tf + k1)
        else:
            norm = 1.0 - b + b * (dl / avg_dl)
            val = (tf * (k1 + 1.0)) / (tf + k1 * norm)
        weighted.append((bucket, float(val)))

    weighted.sort(key=lambda pair: pair[0])
    return models.SparseVector(
        indices=[idx for idx, _ in weighted],
        values=[val for _, val in weighted],
    )


def _hash_embed_one(text: str) -> list[float]:
    """Deterministic 384-d signed feature hashing over unigrams, compounds, and bigrams."""
    vec = [0.0] * DENSE_DIM
    compounds, plain = _extract_tokens(text)

    features: list[tuple[str, float]] = []
    for tok in compounds:
        features.append((f"c:{tok}", 1.5))
    for tok in plain:
        features.append((f"u:{tok}", 1.0))
    for i in range(len(plain) - 1):
        features.append((f"b:{plain[i]}_{plain[i + 1]}", 0.75))

    if not features:
        uniform = 1.0 / math.sqrt(DENSE_DIM)
        return [uniform] * DENSE_DIM

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        dim = h % DENSE_DIM
        sign = 1.0 if ((h >> 32) & 1) == 0 else -1.0
        vec[dim] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        uniform = 1.0 / math.sqrt(DENSE_DIM)
        return [uniform] * DENSE_DIM
    return [v / norm for v in vec]


def _get_fastembed_model(model_name: str = FASTEMBED_MODEL_NAME) -> Any:
    with _FASTEMBED_LOCK:
        cached = _FASTEMBED_CACHE.get(model_name)
        if cached is not None:
            return cached
        from fastembed import TextEmbedding  # lazy import so hash mode needs no ONNX load

        instance = TextEmbedding(model_name=model_name)
        _FASTEMBED_CACHE[model_name] = instance
        return instance


def _is_lock_exception(exc: BaseException) -> bool:
    """Detect Qdrant embedded folder lock errors across Windows/POSIX portalocker versions."""
    if isinstance(exc, (RuntimeError, BlockingIOError, PermissionError)):
        msg = str(exc).lower()
        if "already accessed" in msg or "lock" in msg or isinstance(exc, BlockingIOError):
            return True
    cls_name = exc.__class__.__name__.lower()
    return "lock" in cls_name


class KBStore:
    """Local Qdrant hybrid dense + sparse RRF store over ``knowledge_base/*.md``."""

    def __init__(
        self,
        path: str | None = None,
        kb_dir: str | None = None,
        collection: str | None = None,
        embeddings: str | None = None,
    ) -> None:
        raw_path = path if path is not None else os.getenv("QDRANT_PATH", DEFAULT_QDRANT_PATH)
        if raw_path == ":memory:":
            self._path = ":memory:"
        else:
            p = Path(raw_path)
            self._path = str((p if p.is_absolute() else (REPO_ROOT / p)).resolve())

        raw_kb = kb_dir if kb_dir is not None else os.getenv("KB_DIR", DEFAULT_KB_DIR)
        kb_p = Path(raw_kb)
        self._kb_dir: Path = (kb_p if kb_p.is_absolute() else (REPO_ROOT / kb_p)).resolve()

        self._collection: str = (
            collection if collection is not None else os.getenv("COLLECTION_NAME", DEFAULT_COLLECTION)
        )

        requested_emb = (
            embeddings if embeddings is not None else os.getenv("EMBEDDINGS", DEFAULT_EMBEDDINGS)
        ).strip().lower()
        if requested_emb not in {"fastembed", "hash"}:
            logger.warning("Unknown EMBEDDINGS=%r; falling back to 'hash'.", requested_emb)
            requested_emb = "hash"
        self._embeddings_mode: str = requested_emb

        self._closed: bool = False
        self._in_memory_fallback: bool = False
        self._client = self._open_client(self._path)
        weak_self = weakref.ref(self)
        atexit.register(lambda: (s := weak_self()) is not None and s.close())

        if self._in_memory_fallback or not self._collection_exists() or self.count() == 0:
            if self._kb_dir.is_dir():
                self.index()

    def _open_client(self, target_path: str) -> QdrantClient:
        if target_path == ":memory:":
            return QdrantClient(":memory:")
        try:
            Path(target_path).mkdir(parents=True, exist_ok=True)
            return QdrantClient(path=target_path)
        except Exception as exc:
            if _is_lock_exception(exc):
                logger.warning(
                    "Qdrant storage path %s is locked (%s); falling back to in-memory Qdrant.",
                    target_path,
                    exc,
                )
                self._in_memory_fallback = True
                return QdrantClient(":memory:")
            raise

    @property
    def in_memory_fallback(self) -> bool:
        return self._in_memory_fallback

    def close(self) -> None:
        """Close the underlying Qdrant client (releases local folder lock if held)."""
        if self._closed:
            return
        self._closed = True
        try:
            self._client.close()
        except Exception:
            pass

    def _collection_exists(self) -> bool:
        try:
            return bool(self._client.collection_exists(self._collection))
        except Exception:
            existing = {c.name for c in self._client.get_collections().collections}
            return self._collection in existing

    def _ensure_collection(self) -> None:
        if self._collection_exists():
            return
        self._client.create_collection(
            collection_name=self._collection,
            vectors_config={
                "dense": models.VectorParams(
                    size=DENSE_DIM,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "keyword": models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                )
            },
        )

    def _embed_dense(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._embeddings_mode == "fastembed":
            try:
                model = _get_fastembed_model(FASTEMBED_MODEL_NAME)
                return [[float(x) for x in vec] for vec in model.embed(texts)]
            except Exception as exc:
                logger.warning(
                    "FastEmbed (%s) failed (%s); falling back to deterministic 384-d hash embeddings.",
                    FASTEMBED_MODEL_NAME,
                    exc,
                )
                self._embeddings_mode = "hash"
        return [_hash_embed_one(t) for t in texts]

    def index(self) -> dict[str, int]:
        """Parse and upsert ``knowledge_base/*.md`` chunks into Qdrant (idempotent)."""
        self._ensure_collection()
        if not self._kb_dir.is_dir():
            logger.warning("KB directory does not exist: %s", self._kb_dir)
            return {"chunks": 0}

        parsed_chunks: list[_ParsedChunk] = []
        for md_path in sorted(self._kb_dir.glob("*.md")):
            parsed_chunks.extend(_parse_markdown_file(md_path))

        if not parsed_chunks:
            return {"chunks": 0}

        dense_vectors = self._embed_dense([c.embed_text for c in parsed_chunks])
        domain_counts: Counter[str] = Counter()
        points: list[models.PointStruct] = []

        for chunk, dense_vec in zip(parsed_chunks, dense_vectors, strict=True):
            sparse_vec = _sparse_vector(chunk.embed_text, is_query=False)
            domain_counts[chunk.domain] += 1
            points.append(
                models.PointStruct(
                    id=chunk.point_id,
                    vector={
                        "dense": dense_vec,
                        "keyword": sparse_vec,
                    },
                    payload=chunk.to_payload(),
                )
            )

        self._client.upsert(collection_name=self._collection, points=points, wait=True)

        summary: dict[str, int] = {"chunks": len(points)}
        for domain, cnt in sorted(domain_counts.items()):
            summary[domain] = cnt
        return summary

    def count(self) -> int:
        """Return total number of indexed points in the collection."""
        if not self._collection_exists():
            return 0
        return int(self._client.count(collection_name=self._collection, exact=True).count)

    def search(
        self,
        query: str,
        domain_filter: str | None = None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Hybrid dense + sparse (IDF) search fused with Reciprocal Rank Fusion (RRF)."""
        if top_k <= 0 or not self._collection_exists() or self.count() == 0:
            return []

        if domain_filter:
            q_filter = models.Filter(
                must=[
                    models.FieldCondition(
                        key="domain",
                        match=models.MatchValue(value=domain_filter),
                    )
                ]
            )
        else:
            q_filter = models.Filter(
                must_not=[
                    models.FieldCondition(
                        key="domain",
                        match=models.MatchValue(value="sample_rfp"),
                    )
                ]
            )

        dense_vec = self._embed_dense([query])[0]
        sparse_vec = _sparse_vector(query, is_query=True)
        prefetch_limit = max(top_k * 3, top_k)

        prefetch: list[models.Prefetch] = [
            models.Prefetch(
                query=dense_vec,
                using="dense",
                limit=prefetch_limit,
                filter=q_filter,
            )
        ]
        if sparse_vec.indices:
            prefetch.append(
                models.Prefetch(
                    query=sparse_vec,
                    using="keyword",
                    limit=prefetch_limit,
                    filter=q_filter,
                )
            )

        response = self._client.query_points(
            collection_name=self._collection,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=q_filter,
            limit=top_k,
            with_payload=True,
        )

        results: list[dict[str, Any]] = []
        for point in response.points:
            payload = point.payload or {}
            results.append(
                {
                    "chunk_id": str(payload.get("chunk_id", point.id)),
                    "source": str(payload.get("source", "")),
                    "domain": str(payload.get("domain", "")),
                    "section": str(payload.get("section", "")),
                    "text": str(payload.get("text", "")),
                    "score": float(point.score if point.score is not None else 0.0),
                }
            )
        return results
