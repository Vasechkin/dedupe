#!/usr/bin/env python3
"""Поиск и удаление дубликатов файлов в указанной папке."""

import configparser
import hashlib
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path

CONFIG_FILE = Path(__file__).parent / "config.ini"
CHUNK_SIZE = 1024 * 1024  # 1 MB


def load_config(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"Конфиг не найден: {path}")
    cfg = configparser.ConfigParser()
    cfg.read(path, encoding="utf-8")
    s = cfg["settings"]
    return {
        "path": Path(s["path"]).expanduser(),
        "action": s.get("action", "dry_run").strip().lower(),
        "duplicates_dir": Path(s.get("duplicates_dir", "")).expanduser()
        if s.get("duplicates_dir") else None,
        "min_size": int(s.get("min_size", "0")),
        "skip_empty": s.getboolean("skip_empty", True),
        "ignore_ext": {
            e.strip().lower()
            for e in s.get("ignore_ext", "").split(",")
            if e.strip()
        },
    }


def file_hash(path: Path) -> str:
    """SHA-256 содержимого файла."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            h.update(chunk)
    return h.hexdigest()


def collect_files(root: Path, cfg: dict) -> list[Path]:
    files = []
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            p = Path(dirpath) / name
            # Не трогаем саму папку дублей
            if cfg["duplicates_dir"] and cfg["duplicates_dir"] in p.parents:
                continue
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            if cfg["skip_empty"] and size == 0:
                continue
            if size < cfg["min_size"]:
                continue
            if p.suffix.lower() in cfg["ignore_ext"]:
                continue
            files.append(p)
    return files


def find_duplicates(files: list[Path]) -> dict[str, list[Path]]:
    # Сначала группируем по размеру — экономит хеширование
    by_size: dict[int, list[Path]] = defaultdict(list)
    for f in files:
        try:
            by_size[f.stat().st_size].append(f)
        except OSError:
            continue

    by_hash: dict[str, list[Path]] = defaultdict(list)
    for size, group in by_size.items():
        if len(group) < 2:
            continue
        for f in group:
            try:
                by_hash[file_hash(f)].append(f)
            except OSError as e:
                print(f"  ! Не удалось прочитать {f}: {e}")

    return {h: paths for h, paths in by_hash.items() if len(paths) > 1}


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def handle_duplicates(dupes: dict[str, list[Path]], cfg: dict) -> None:
    action = cfg["action"]
    total_freed = 0
    total_removed = 0

    for i, (h, paths) in enumerate(dupes.items(), 1):
        # Первый файл — «оригинал», остальные — дубли
        paths.sort(key=lambda p: (len(str(p)), str(p)))
        original, *copies = paths
        print(f"\n[{i}] Дубликат (hash {h[:12]}…):")
        print(f"    ○ оставить: {original}")

        for dup in copies:
            size = dup.stat().st_size
            total_freed += size
            total_removed += 1

            if action == "dry_run":
                print(f"    ✗ удалить: {dup}  ({human_size(size)})")
            elif action == "delete":
                try:
                    dup.unlink()
                    print(f"    ✓ удалён: {dup}  ({human_size(size)})")
                except OSError as e:
                    print(f"    ! Ошибка удаления {dup}: {e}")
            elif action == "move":
                dst_dir = cfg["duplicates_dir"]
                if not dst_dir:
                    sys.exit("action=move, но duplicates_dir не задан в конфиге")
                try:
                    rel = dup.relative_to(cfg["path"])
                except ValueError:
                    rel = Path(dup.name)
                dst = dst_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                # Не затираем существующие
                base, ext = dst.stem, dst.suffix
                n = 1
                while dst.exists():
                    dst = dst.with_name(f"{base}_{n}{ext}")
                    n += 1
                try:
                    shutil.move(str(dup), str(dst))
                    print(f"    → перемещён: {dst}  ({human_size(size)})")
                except OSError as e:
                    print(f"    ! Ошибка перемещения {dup}: {e}")
            else:
                sys.exit(f"Неизвестное действие: {action}")

    print("\n" + "=" * 60)
    print(f"Групп дублей:       {len(dupes)}")
    print(f"Файлов обработано:  {total_removed}")
    print(f"Освобождено:        {human_size(total_freed)}")
    print(f"Режим:              {action}")


def main():
    cfg = load_config(CONFIG_FILE)
    root = cfg["path"]

    if not root.exists():
        sys.exit(f"Папка не существует: {root}")
    if not root.is_dir():
        sys.exit(f"Это не папка: {root}")

    print(f"Сканирую: {root}")
    print(f"Режим:    {cfg['action']}\n")

    files = collect_files(root, cfg)
    print(f"Найдено файлов: {len(files)}")

    dupes = find_duplicates(files)
    if not dupes:
        print("Дубликатов не найдено.")
        return

    handle_duplicates(dupes, cfg)


if __name__ == "__main__":
    main()
