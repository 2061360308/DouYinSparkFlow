"""抖音表情资源：按文件名读取表情名称与图片路径。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_SUFFIX_PRIORITY = {".png": 0, ".webp": 1, ".gif": 2, ".jpg": 3, ".jpeg": 4}

DEFAULT_DIR = Path(__file__).resolve().parent / "default"
DYNAMIC_DIR = Path(__file__).resolve().parent / "dynamic"


@dataclass(frozen=True)
class Emoji:
    name: str
    path: Path
    kind: str

    @property
    def suffix(self) -> str:
        return self.path.suffix.lower()


def _normalize_name(name) -> str:
    text = str(name or "").strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    return text


def _iter_images(directory: Path, kind: str) -> list[Emoji]:
    if not directory.is_dir():
        return []
    found: dict[str, Emoji] = {}
    for path in directory.iterdir():
        if not path.is_file() or path.name.startswith("."):
            continue
        suffix = path.suffix.lower()
        if suffix not in IMAGE_SUFFIXES:
            continue
        name = path.name[: -len(path.suffix)] if path.suffix else path.name
        if not name:
            continue
        key = name.casefold()
        current = found.get(key)
        if current is None or _SUFFIX_PRIORITY.get(suffix, 99) < _SUFFIX_PRIORITY.get(
            current.suffix, 99
        ):
            found[key] = Emoji(name=name, path=path, kind=kind)
    return sorted(found.values(), key=lambda item: (item.name.casefold(), item.name))


def list_default() -> list[Emoji]:
    return _iter_images(DEFAULT_DIR, "default")


def list_dynamic() -> list[Emoji]:
    return _iter_images(DYNAMIC_DIR, "dynamic")


def iter_default():
    yield from list_default()


def iter_dynamic():
    yield from list_dynamic()


def default_names() -> list[str]:
    return [item.name for item in list_default()]


def dynamic_names() -> list[str]:
    return [item.name for item in list_dynamic()]


def _find(directory: Path, kind: str, name) -> Path | None:
    target = _normalize_name(name)
    if not target:
        return None
    items = _iter_images(directory, kind)
    for item in items:
        if item.name == target:
            return item.path
    key = target.casefold()
    for item in items:
        if item.name.casefold() == key:
            return item.path
    return None


def find_default(name) -> Path | None:
    return _find(DEFAULT_DIR, "default", name)


def find_dynamic(name) -> Path | None:
    return _find(DYNAMIC_DIR, "dynamic", name)


__all__ = [
    "DEFAULT_DIR",
    "DYNAMIC_DIR",
    "IMAGE_SUFFIXES",
    "Emoji",
    "default_names",
    "dynamic_names",
    "find_default",
    "find_dynamic",
    "iter_default",
    "iter_dynamic",
    "list_default",
    "list_dynamic",
]
