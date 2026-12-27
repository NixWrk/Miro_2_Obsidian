# utils.py
from pathlib import Path
import re
import os

MAX_FILENAME_LENGTH = 200


def extract_doc_format_title(html: str) -> str:
    if not html:
        return "doc"
    text = re.sub(r"<[^>]+>", "", html)
    text = text.strip()
    return text[:100] if text else "doc"


def add_extension_unique(base_path: Path, ext: str) -> Path:
    parent, stem = base_path.parent, base_path.stem
    if ext and not ext.startswith("."):
        ext = "." + ext
    cand = parent / f"{stem}{ext}"
    i = 1
    while cand.exists():
        cand = parent / f"{stem} ({i}){ext}"
        i += 1
    return cand


def allocate_unique_batch_names(base_paths: list[Path]) -> list[Path]:
    """
    На вход — список желаемых путей (могут дублироваться).
    Возвращает список таких же длин, но уникальных путей:
    - сначала проверяем существование на диске;
    - затем учитываем дубликаты внутри этого же запуска.
    """
    # Extensionless names get their suffix from the HTTP response, after
    # parallel downloads start. Reserve the entire stem until then. Include
    # existing files and compare case-insensitively for portable exports.
    used = set()
    stems = set()
    unknown_extensions = set()
    for folder in {p.parent for p in base_paths}:
        if folder.is_dir():
            for existing in folder.iterdir():
                used.add(str(existing).casefold())
                stems.add(str(existing.with_suffix("")).casefold())
    result = []
    next_index = {}

    for p in base_paths:
        parent, stem, ext = p.parent, p.stem, p.suffix
        key = str(p).casefold()
        idx = next_index.get(key, 0)
        while True:
            cand = p if idx == 0 else parent / f"{stem} ({idx}){ext}"
            name_key = str(cand).casefold()
            stem_key = str(cand.with_suffix("")).casefold()
            idx += 1
            if name_key in used or stem_key in unknown_extensions or (not ext and stem_key in stems):
                continue
            break
        next_index[key] = idx
        used.add(name_key)
        stems.add(stem_key)
        if not ext:
            unknown_extensions.add(stem_key)
        result.append(cand)

    return result


def make_unique_in_batch(base_paths: list[Path]) -> list[Path]:
    """
    Гарантирует уникальность имён только внутри текущей партии.
    1-й файл с именем 'name.ext' остаётся как есть,
    2-й -> 'name (1).ext', 3-й -> 'name (2).ext', и т.д.
    Проверка существования на диске здесь НЕ выполняется.
    """
    counters: dict[tuple[Path, str, str], int] = {}
    result: list[Path] = []

    for p in base_paths:
        parent, stem, ext = p.parent, p.stem, p.suffix
        key = (parent, stem, ext)
        n = counters.get(key, 0)

        cand = p if n == 0 else parent / f"{stem} ({n}){ext}"
        counters[key] = n + 1

        # на всякий случай избегаем совпадений с уже выданными из-за коллизий
        while cand in result:
            n = counters[key]
            cand = parent / f"{stem} ({n}){ext}"
            counters[key] = n + 1

        result.append(cand)

    return result


_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def safe_filename(name: str) -> str:
    """Return a filename that is portable to Windows and safe for local output."""
    name = re.sub(r'[\x00-\x1f\\/*?:"<>|]', "_", str(name or "file")).rstrip(" .")
    if not name:
        name = "file"
    if name.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        name = f"_{name}"
    if len(name) > MAX_FILENAME_LENGTH:
        root, ext = os.path.splitext(name)
        name = root[: MAX_FILENAME_LENGTH - len(ext)] + ext
    return name

def ensure_unique_filename(path: Path) -> Path:
    """
    Возвращает уникальное имя файла: name.ext -> name (1).ext ...
    Если расширения нет — учитывает также name.*.
    """
    parent = path.parent
    stem = path.stem
    ext = path.suffix
    counter = 1

    if ext:
        candidate = parent / f"{stem}{ext}"
        while candidate.exists():
            candidate = parent / f"{stem} ({counter}){ext}"
            counter += 1
        return candidate

    # без расширения: проверяем и stem и stem.*
    candidate = parent / stem
    if not candidate.exists() and not any(parent.glob(f"{stem}.*")):
        return candidate

    while True:
        candidate = parent / f"{stem} ({counter})"
        if not candidate.exists() and not any(parent.glob(f"{stem} ({counter}).*")):
            return candidate
        counter += 1


def compute_target_filename(
    item: dict, safe_team: str, safe_board: str, rename_files: bool, is_image: bool
) -> str:
    """
    Вычисляет целевое имя файла для элемента доски.
    Обрабатывает image, document и doc_format (→ .pdf).
    """
    t = item.get("type")
    data = item.get("data") if isinstance(item.get("data"), dict) else {}

    if t == "doc_format":
        base = extract_doc_format_title(data.get("html", "")) or item.get("id", "doc")
        ext = ".pdf"
    elif t == "embed":
        # Для embed: base — из title (без расширения), ext — из previewUrl
        raw_title = (
            data.get("title") or data.get("providerName") or item.get("id", "embed")
        )
        base = Path(raw_title).stem  # убираем возможное расширение из title
        preview_url = data.get("previewUrl", "")
        ext = Path(preview_url.split("?")[0]).suffix if preview_url else ""
        # Если расширение не определяется из URL — оставляем пустым,
        # download_resource_with_redirect угадает по Content-Type
    else:
        title = data.get("title")
        if title:
            p = Path(title)
            base, ext = p.stem, p.suffix
        else:
            base, ext = item.get("id", "file"), ""
        if not ext:
            url = data.get("imageUrl" if is_image else "documentUrl", "")
            if url:
                ext = Path(url.split("?")[0]).suffix

    base = safe_filename(base)
    return safe_filename(f"{safe_team}_{safe_board}_{base}{ext}" if rename_files else f"{base}{ext}")
