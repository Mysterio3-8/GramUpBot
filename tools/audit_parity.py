"""Аудит паритета: каждая кнопка/колбэк должна иметь обработчик.

Запуск: python tools/audit_parity.py
Код возврата 1, если есть кнопки без обработчика (мёртвые кнопки).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"

CALLBACK_RE = re.compile(r'callback_data=(?:f)?"([^"]+)"')
TEXT_BTN_RE = re.compile(r'KeyboardButton\(text="([^"]+)"')


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def norm_callback(value: str) -> str:
    """f-string -> шаблон с * вместо подстановок."""
    return re.sub(r"\{[^}]*\}", "*", value)


def collect_callbacks() -> set[str]:
    out: set[str] = set()
    for path in APP.rglob("*.py"):
        for m in CALLBACK_RE.finditer(read(path)):
            out.add(norm_callback(m.group(1)))
    return {c for c in out if c}


def collect_text_buttons() -> set[str]:
    """Только reply-клавиатура (main_menu): inline-кнопки живут на колбэках."""
    src = read(APP / "keyboards.py")
    m = re.search(r"def main_menu\(\).*?(?=\ndef )", src, re.S)
    body = m.group(0) if m else ""
    return set(TEXT_BTN_RE.findall(body))


def collect_handlers() -> tuple[set[str], set[str], set[str]]:
    exact: set[str] = set()
    prefixes: set[str] = set()
    texts: set[str] = set()
    for path in list((APP / "handlers").glob("*.py")) + [APP / "help_bot.py"]:
        src = read(path)
        exact.update(m.group(1) for m in re.finditer(r'F\.data\s*==\s*"([^"]+)"', src))
        prefixes.update(m.group(1) for m in re.finditer(r'F\.data\.startswith\(\s*"([^"]+)"', src))
        # F.data.in_({...}) / ( ... ) — берём все строковые литералы внутри
        for m in re.finditer(r"F\.data\.in_\(\s*[\[({]([^)\]}]+)[\]})]", src):
            exact.update(re.findall(r'"([^"]+)"', m.group(1)))
        for m in re.finditer(r"F\.data\.regexp\(\s*r?\"([^\"]+)\"", src):
            prefixes.add(m.group(1).replace("^", "").replace("\\", ""))
        texts.update(m.group(1) for m in re.finditer(r'F\.text\s*==\s*"([^"]+)"', src))
        texts.update(TEXT_BTN_RE.findall(src))
    return exact, prefixes, texts


def covered(cb: str, exact: set[str], prefixes: set[str]) -> bool:
    if cb in exact:
        return True
    for p in prefixes:
        if cb.startswith(p):
            return True
        if "*" in cb and re.fullmatch(cb.replace("*", ".*"), p):
            return True
    return False


def main() -> int:
    callbacks = sorted(collect_callbacks())
    exact, prefixes, texts = collect_handlers()
    buttons = sorted(collect_text_buttons())

    dead = [c for c in callbacks if not covered(c, exact, prefixes)]
    dead_text = [t for t in buttons if t not in texts]

    print("=== КОЛБЭКИ ===")
    print(f"всего: {len(callbacks)}, обработчиков (точных): {len(exact)}, префиксов: {len(prefixes)}")
    if dead:
        print("БЕЗ ОБРАБОТЧИКА:")
        for c in dead:
            print("  -", c)
    else:
        print("все колбэки покрыты ✅")

    print("\n=== REPLY-КНОПКИ ===")
    print(f"всего: {len(buttons)}")
    if dead_text:
        print("БЕЗ ОБРАБОТЧИКА:")
        for t in dead_text:
            print("  -", t)
    else:
        print("все кнопки покрыты ✅")

    print("\n=== ОБРАБОТЧИКИ БЕЗ КНОПОК (мертвый код / команды) ===")
    unused_prefix = sorted(p for p in prefixes if not any(c.startswith(p) for c in callbacks))
    if unused_prefix:
        for p in unused_prefix:
            print("  - префикс", p)
    else:
        print("нет")

    return 1 if (dead or dead_text) else 0


if __name__ == "__main__":
    sys.exit(main())
