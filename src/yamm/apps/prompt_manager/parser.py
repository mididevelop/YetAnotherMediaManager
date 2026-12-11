"""Parsers turning prompt sidecar files into :class:`PromptData`.

Three layouts are understood (all are JSON files next to the generated image):

* ``legacy``: ``{"meta": {"id", "date", "w", "h"}, "info": {"prompt", "negativePrompt",
  "seed", "guidanceScale", "starter", "ending", ...}}``; values are often strings, a seed
  may be appended to the prompt as ``seed:::1234`` and ``onInsert`` is a generator
  artefact.
* ``canonical``: the image-dedup schema ``{"meta", "prompt": {"core", "starter",
  "ending", "negative", "effective"}, "gen": {"model", "sampler", "seed", "steps",
  "cfgScale", ...}, "src", "mime"}``.
* ``tornado``: flat export ``{"filename", "generated", "prompt", "negativePrompt",
  "model", "seed", "cfgScale", "sampler", "resolution": "WxH", ...}``.

``meta.id`` (or ``filename``) is the name of the image without extension; it links a
prompt to its image in the same folder.

Generators do not always write valid JSON: raw line breaks or tabs inside texts, a
byte order mark, bytes that are no UTF-8 (read as Windows-1252) and NUL characters
(which PostgreSQL does not store) are tolerated when reading; the files stay as they are.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from yamm.shared.files import MEDIA_SUFFIXES

FORMAT_LEGACY = "legacy"
FORMAT_CANONICAL = "canonical"
FORMAT_TORNADO = "tornado"

_WS_RE = re.compile(r"\s+")
_SEED_SUFFIX_RE = re.compile(r"\s*\(?\s*seed:::(\d+)\s*\)?\s*$", re.IGNORECASE)
_MJ_PREFIX_RE = re.compile(r"^midjourney-style prompt:\s*", re.IGNORECASE)
#: file suffixes of prompt sidecars, longest first
_SIDECAR_SUFFIXES = (".info.json", ".json")


class PromptParseError(ValueError):
    """The file cannot be read as a prompt sidecar."""


class NotAPromptError(PromptParseError):
    """Valid JSON, but not a prompt in one of the known layouts (e.g. another export)."""


@dataclass(frozen=True, slots=True)
class PromptData:
    """A generation prompt with its sampling parameters, independent of the source layout."""

    core: str
    starter: str | None = None
    ending: str | None = None
    negative: str | None = None
    model: str | None = None
    sampler: str | None = None
    seed: int | None = None
    steps: int | None = None
    cfg_scale: float | None = None
    width: int | None = None
    height: int | None = None
    generated_at: datetime | None = None
    #: name of the image without extension (``meta.id`` / ``filename``)
    key: str | None = None
    format: str = FORMAT_LEGACY

    @property
    def effective(self) -> str:
        """The prompt as sent to the generator: ``starter core ending``."""
        return normalise(" ".join(p for p in (self.starter, self.core, self.ending) if p))

    @property
    def effective_hash(self) -> str:
        """Stable hash of :attr:`effective`; equal prompts share it."""
        return text_hash(self.effective)


def normalise(text: str) -> str:
    """Collapse whitespace runs (including newlines) to one space and strip the ends."""
    return _WS_RE.sub(" ", text).strip()


def text_hash(text: str) -> str:
    """Return the SHA-1 hex digest of ``text`` (identifies equal prompts)."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _text(value: Any) -> str | None:
    """Normalised text; empty values become ``None``."""
    if value is None:
        return None
    return normalise(str(value)) or None


def _int(value: Any) -> int | None:
    """Convert ``value`` to ``int``; empty or invalid values become ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


def _float(value: Any) -> float | None:
    """Convert ``value`` to ``float``; empty or invalid values become ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _epoch_ms(value: Any) -> datetime | None:
    if (ms := _int(value)) is None or ms <= 0:  # 0: no date recorded
        return None
    try:
        return datetime.fromtimestamp(ms / 1000, UTC)
    except OverflowError, OSError, ValueError:
        return None


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _resolution(value: Any) -> tuple[int | None, int | None]:
    """Split a ``"WxH"`` string into width and height."""
    if not isinstance(value, str) or "x" not in value.lower():
        return None, None
    w, _, h = value.lower().partition("x")
    return _int(w), _int(h)


def _image_key(name: Any) -> str | None:
    """Image name without a known image extension (``a.png`` → ``a``)."""
    if not isinstance(name, str) or not name.strip():
        return None
    path = Path(name.strip())
    return path.stem if path.suffix.lower() in MEDIA_SUFFIXES else path.name


def _split_seed(prompt: str) -> tuple[str, int | None]:
    """Strip a trailing ``seed:::1234`` from ``prompt`` and return it separately."""
    if match := _SEED_SUFFIX_RE.search(prompt):
        return prompt[: match.start()], int(match.group(1))
    return prompt, None


def _meta(data: dict[str, Any]) -> dict[str, Any]:
    meta = data.get("meta")
    return meta if isinstance(meta, dict) else {}


def _parse_legacy(data: dict[str, Any]) -> PromptData:
    info: dict[str, Any] = data["info"]
    meta = _meta(data)
    core, embedded_seed = _split_seed(str(info.get("prompt") or ""))
    seed = _int(info.get("seed"))
    return PromptData(
        core=normalise(_MJ_PREFIX_RE.sub("", normalise(core))),
        starter=_text(info.get("starter")),
        ending=_text(info.get("ending")),
        negative=_text(info.get("negativePrompt")),
        seed=seed if seed is not None else embedded_seed,
        cfg_scale=_float(info.get("guidanceScale", info.get("cfgScale"))),
        width=_int(meta.get("w")),
        height=_int(meta.get("h")),
        generated_at=_epoch_ms(meta.get("date")),
        key=_text(meta.get("id")),
        format=FORMAT_LEGACY,
    )


def _parse_canonical(data: dict[str, Any]) -> PromptData:
    prompt: dict[str, Any] = data["prompt"]
    gen: dict[str, Any] = raw if isinstance(raw := data.get("gen"), dict) else {}
    meta = _meta(data)
    return PromptData(
        core=normalise(str(prompt.get("core") or "")),
        starter=_text(prompt.get("starter")),
        ending=_text(prompt.get("ending")),
        negative=_text(prompt.get("negative")),
        model=_text(gen.get("model")),
        sampler=_text(gen.get("sampler")),
        seed=_int(gen.get("seed")),
        steps=_int(gen.get("steps")),
        cfg_scale=_float(gen.get("cfgScale")),
        width=_int(meta.get("w")),
        height=_int(meta.get("h")),
        generated_at=_epoch_ms(meta.get("date")),
        key=_text(meta.get("id")),
        format=FORMAT_CANONICAL,
    )


def _parse_tornado(data: dict[str, Any]) -> PromptData:
    width, height = _resolution(data.get("resolution"))
    return PromptData(
        core=normalise(str(data.get("prompt") or "")),
        negative=_text(data.get("negativePrompt")),
        model=_text(data.get("model")),
        sampler=_text(data.get("sampler")),
        seed=_int(data.get("seed")),
        steps=_int(data.get("steps")),
        cfg_scale=_float(data.get("cfgScale")),
        width=width,
        height=height,
        generated_at=_iso(data.get("generated")),
        key=_image_key(data.get("filename")),
        format=FORMAT_TORNADO,
    )


def parse_prompt_dict(data: Any) -> PromptData:
    """Build :class:`PromptData` from any supported layout."""
    if not isinstance(data, dict):
        raise NotAPromptError("not a JSON object")
    if isinstance(data.get("info"), dict):
        parsed = _parse_legacy(data)
    elif isinstance(data.get("prompt"), dict):
        parsed = _parse_canonical(data)
    elif isinstance(data.get("prompt"), str):
        parsed = _parse_tornado(data)
    else:
        raise NotAPromptError("no prompt found")
    if not parsed.effective:
        raise NotAPromptError("empty prompt")
    return parsed


def sidecar_key(path: Path) -> str:
    """Return the image name a sidecar file name points to (``a.info.json`` → ``a``)."""
    name = path.name
    for suffix in _SIDECAR_SUFFIXES:
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def is_prompt_sidecar(path: Path) -> bool:
    """Return whether ``path`` may be a prompt sidecar (``*.json``, no hidden files)."""
    return path.suffix.lower() == ".json" and not path.name.startswith(".")


def _decode(content: bytes) -> str:
    """UTF-8 text of a file (without byte order mark), Windows-1252 if it is no UTF-8."""
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _clean(value: Any) -> Any:
    """``value`` without NUL characters and lone surrogates in its strings (and keys)."""
    if isinstance(value, str):
        value = value.replace("\0", "")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            value = value.encode("utf-8", errors="replace").decode("utf-8")
        return value
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def read_json(content: bytes) -> Any:
    """Parse JSON leniently: control characters inside strings and a BOM are accepted."""
    return _clean(json.loads(_decode(content), strict=False))


def load_prompt_file(path: Path) -> tuple[PromptData, dict[str, Any]]:
    """Read and parse one sidecar; return the prompt and the raw JSON (blocking)."""
    try:
        raw = read_json(path.read_bytes())
    except json.JSONDecodeError as exc:
        raise PromptParseError(f"invalid JSON: {exc}") from exc
    return parse_prompt_dict(raw), raw
