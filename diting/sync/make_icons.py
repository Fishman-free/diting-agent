"""从品牌图生成 PWA 图标（192/512 + maskable），可重跑：品牌图更新后再执行一次即可。

  python -m diting.sync.make_icons [--source PATH]

maskable 版本在深墨底上把图形缩到安全区（中心 80%），避免被手机桌面圆角/异形遮罩裁掉。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List, Optional

from PIL import Image

_REPO = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = _REPO / "apps" / "desktop" / "public" / "diting.png"
OUT_DIR = Path(__file__).resolve().parent / "static" / "icons"
BG = (17, 19, 24, 255)  # #111318
SIZES = (192, 512)


def _fit(src: Image.Image, size: int, scale: float) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), BG)
    inner = max(1, int(size * scale))
    ratio = inner / max(src.width, src.height)  # 源图可能小于目标（256→512），允许放大
    art = src.resize((max(1, round(src.width * ratio)), max(1, round(src.height * ratio))), Image.LANCZOS)
    canvas.alpha_composite(art, ((size - art.width) // 2, (size - art.height) // 2))
    return canvas


def make_icons(source: Path = DEFAULT_SOURCE, out_dir: Path = OUT_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    src = Image.open(source).convert("RGBA")
    written: list[Path] = []
    for size in SIZES:
        for suffix, scale in (("", 0.92), ("-maskable", 0.72)):
            path = out_dir / f"icon-{size}{suffix}.png"
            _fit(src, size, scale).convert("RGB").save(path, optimize=True)
            written.append(path)
    apple = out_dir / "apple-touch-icon.png"
    _fit(src, 180, 0.86).convert("RGB").save(apple, optimize=True)
    written.append(apple)
    return written


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="生成谛听 PWA 图标")
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    args = ap.parse_args(argv)
    for p in make_icons(args.source):
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
