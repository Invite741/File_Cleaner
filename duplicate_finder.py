"""Логика поиска «мусорных» копий файлов.

Находит файлы, имена которых похожи на случайно скачанные повторно копии:
    Practice task 1 (1).pdf
    Practice task 1 (1) (1).pdf
    report(2).docx
    photo - Copy.jpg / photo - копия.jpg
и группирует их вместе с оригиналом (файлом без такого суффикса).
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# Один «копийный» суффикс в конце имени (без расширения).
_SUFFIX_RE = re.compile(
    r"(?:"
    r"\s*\(\d{1,3}\)"                       # " (1)", "(2)"
    r"|\s*-\s*(?:copy|копия)(?:\s*\(\d{1,3}\))?"  # " - Copy", " - копия (2)"
    r"|\s+(?:copy|копия)"                   # " copy", " копия"
    r")$",
    re.IGNORECASE,
)


def split_name(filename: str) -> tuple[str, str]:
    """Разделить имя на (stem, ext), учитывая составные расширения (.tar.gz)."""
    lower = filename.lower()
    for double in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lower.endswith(double) and len(filename) > len(double):
            return filename[: -len(double)], filename[-len(double):]
    stem, ext = os.path.splitext(filename)
    return stem, ext


def base_name(filename: str) -> tuple[str, int]:
    """Вернуть «чистое» имя файла и число срезанных копийных суффиксов.

    >>> base_name("Practice task 1 (1) (1).pdf")
    ('Practice task 1.pdf', 2)
    """
    stem, ext = split_name(filename)
    count = 0
    while True:
        m = _SUFFIX_RE.search(stem)
        if not m or m.start() == 0:  # не срезаем имя целиком, напр. "(1).txt"
            break
        stem = stem[: m.start()].rstrip()
        count += 1
    return stem + ext, count


def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


@dataclass
class CopyFile:
    path: Path
    size: int
    level: int            # сколько суффиксов вида "(1)" в имени
    identical: bool | None = None  # совпадает ли содержимое с оригиналом


@dataclass
class DuplicateGroup:
    folder: Path
    base: str                 # «чистое» имя
    original: Path | None     # оригинал, если он есть в папке
    keeper: Path              # файл, который оставляем
    copies: list[CopyFile] = field(default_factory=list)

    @property
    def wasted(self) -> int:
        return sum(c.size for c in self.copies)


def scan(root: str | Path, recursive: bool = True, compare_content: bool = True,
         progress=None, stop_flag=None) -> list[DuplicateGroup]:
    """Просканировать папку и вернуть группы копий.

    progress(text) — необязательный колбэк для отображения хода работы.
    stop_flag() -> bool — необязательная функция для отмены.
    """
    root = Path(root)
    groups: list[DuplicateGroup] = []

    if recursive:
        walker = os.walk(root)
    else:
        walker = [(str(root), [], [e.name for e in os.scandir(root) if e.is_file()])]

    for dirpath, _dirs, files in walker:
        if stop_flag and stop_flag():
            break
        folder = Path(dirpath)
        if progress:
            progress(str(folder))

        buckets: dict[str, list[tuple[str, int, int]]] = {}
        for name in files:
            p = folder / name
            if p.is_symlink() or not p.is_file():
                continue
            base, level = base_name(name)
            try:
                size = p.stat().st_size
            except OSError:
                continue
            buckets.setdefault(base.lower(), []).append((name, level, size))

        for items in buckets.values():
            if not any(level > 0 for _, level, _ in items):
                continue  # нет ни одной копии
            items.sort(key=lambda t: (t[1], t[0]))
            base = base_name(items[0][0])[0]
            original = next((folder / n for n, lvl, _ in items if lvl == 0), None)
            keeper_name = items[0][0]
            keeper = folder / keeper_name
            if len(items) == 1:
                # Только "file (1).pdf" без оригинала — это не мусор, а единственный файл.
                continue

            group = DuplicateGroup(folder, base, original, keeper)
            keeper_size = items[0][2]
            keeper_hash = None
            for name, level, size in items[1:]:
                c = CopyFile(folder / name, size, level)
                if compare_content:
                    if size != keeper_size:
                        c.identical = False
                    else:
                        try:
                            if keeper_hash is None:
                                keeper_hash = file_hash(keeper)
                            c.identical = file_hash(c.path) == keeper_hash
                        except OSError:
                            c.identical = None
                group.copies.append(c)
            groups.append(group)

    groups.sort(key=lambda g: (str(g.folder).lower(), g.base.lower()))
    return groups


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} Б"
