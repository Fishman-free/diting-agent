"""重新生成谛听全部品牌图标：「听波」标记。

造型：墨底圆角方形；左侧一枚朱砂圆点，右侧三道象牙白同心弧向外扩散。
弧是「听」（声波由近及远），圆点是「辨」（从噪声里留下的那一个真信号），
最外一道弧减淡，表示越远的信号越需要甄别。不使用文字，16px 下仍可辨认：
≤32px 走简化版（两道弧、加粗描边）。

产物（全部由本脚本生成，改造型只改这里）：
  assets/diting.svg                     矢量母版
  assets/diting.ico                     快捷方式图标（16–256 多尺寸）
  apps/desktop/assets/icon(.dark).png/.ico   Electron 窗口/安装包图标
  apps/desktop/public/diting(-dark).png      应用内品牌标记（BrandMark）
  apps/desktop/public/apple-touch-icon.png   favicon / 托盘
  diting/sync/static/icons/*                 手机端 PWA（经 diting.sync.make_icons 派生）

用法：.venv/Scripts/python.exe scripts/make_icon.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent

INK = (17, 19, 24)          # #111318
IVORY = (237, 230, 214)     # #EDE6D6
CINNABAR = (217, 72, 43)    # #D9482B

# 几何（以边长为 1 的单位画布表示）
INSET = 0.035               # 圆角方形外边距
CORNER = 0.22               # 圆角半径
CX, CY = 0.325, 0.5         # 声源（朱砂点）位置
DOT_R = 0.07
# 弧由内向外逐道收窄（56°→42°→28° 半张角）：声波越远越聚焦，读作「侧耳细听」，
# 避开 Wi-Fi/NFC 那种等角同心弧。
FULL = {"radii": (0.19, 0.29, 0.39), "spans": (56, 42, 28), "stroke": 0.06, "alpha": (255, 255, 150)}
SMALL = {"radii": (0.2, 0.38), "spans": (54, 34), "stroke": 0.09, "alpha": (255, 255)}
SMALL_DOT_R = 0.09
# 16px：只留朱砂点 + 一道弧，弧与点之间至少 2px 暗缝
TINY = {"radii": (0.33,), "spans": (50,), "stroke": 0.15, "alpha": (255,)}
TINY_DOT_R = 0.12
RIM = (76, 82, 96)          # 深色任务栏上的 1px 描边，避免墨底与背景糊成一片


def _arc(draw: ImageDraw.ImageDraw, s: int, r: float, span: float, w: float, color, alpha: int) -> None:
    """圆头描边弧：PIL 的 arc 没有圆头，端点补两枚圆。"""
    cx, cy, rr, ww = CX * s, CY * s, r * s, w * s
    fill = color + (alpha,)
    box = [cx - rr - ww / 2, cy - rr - ww / 2, cx + rr + ww / 2, cy + rr + ww / 2]
    draw.arc(box, -span, span, fill=fill, width=round(ww))
    for ang in (-span, span):
        ex = cx + rr * math.cos(math.radians(ang))
        ey = cy + rr * math.sin(math.radians(ang))
        draw.ellipse([ex - ww / 2, ey - ww / 2, ex + ww / 2, ey + ww / 2], fill=fill)


def render(size: int, *, small: bool = False) -> Image.Image:
    """4× 超采样后缩小，保证弧线边缘干净。"""
    ss = size * 4
    base = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    m = INSET * ss
    rim = max(4, round(ss / 256 * 2))  # 输出约 1px
    d.rounded_rectangle([m, m, ss - m, ss - m], radius=CORNER * ss, fill=RIM + (255,))
    d.rounded_rectangle([m + rim, m + rim, ss - m - rim, ss - m - rim],
                        radius=CORNER * ss - rim, fill=INK + (255,))

    tiny = small and size <= 16
    spec = TINY if tiny else (SMALL if small else FULL)
    # 每道弧单独画在透明层再合成，避免半透明弧与端点圆叠加出深浅不一
    for r, span, a in zip(spec["radii"], spec["spans"], spec["alpha"]):
        layer = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
        _arc(ImageDraw.Draw(layer), ss, r, span, spec["stroke"], IVORY, 255)
        if a < 255:
            layer.putalpha(layer.getchannel("A").point(lambda v, a=a: v * a // 255))
        base.alpha_composite(layer)

    dr = (TINY_DOT_R if tiny else SMALL_DOT_R if small else DOT_R) * ss
    d = ImageDraw.Draw(base)
    d.ellipse([CX * ss - dr, CY * ss - dr, CX * ss + dr, CY * ss + dr], fill=CINNABAR + (255,))
    return base.resize((size, size), Image.LANCZOS)


def svg() -> str:
    def arc_path(r: float, span: float) -> str:
        x0 = CX + r * math.cos(math.radians(-span))
        y0 = CY + r * math.sin(math.radians(-span))
        x1 = CX + r * math.cos(math.radians(span))
        y1 = CY + r * math.sin(math.radians(span))
        k = 1024
        return f"M{x0 * k:.1f} {y0 * k:.1f} A{r * k:.1f} {r * k:.1f} 0 0 1 {x1 * k:.1f} {y1 * k:.1f}"

    k = 1024
    m, rr = INSET * k, CORNER * k
    hexc = "#{:02X}{:02X}{:02X}"
    arcs = "\n".join(
        f'  <path d="{arc_path(r, span)}" fill="none" stroke="{hexc.format(*IVORY)}" '
        f'stroke-width="{FULL["stroke"] * k:.1f}" stroke-linecap="round"'
        + (f' stroke-opacity="{a / 255:.2f}"' if a < 255 else "") + "/>"
        for r, span, a in zip(FULL["radii"], FULL["spans"], FULL["alpha"])
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" role="img" aria-label="谛听 Diting">\n'
        f'  <rect x="{m:.1f}" y="{m:.1f}" width="{k - 2 * m:.1f}" height="{k - 2 * m:.1f}" rx="{rr:.1f}" '
        f'fill="{hexc.format(*INK)}" stroke="{hexc.format(*RIM)}" stroke-width="8"/>\n{arcs}\n'
        f'  <circle cx="{CX * k:.1f}" cy="{CY * k:.1f}" r="{DOT_R * k:.1f}" fill="{hexc.format(*CINNABAR)}"/>\n'
        "</svg>\n"
    )


def ico(path: Path) -> None:
    """多尺寸 ICO：≤32px 用简化版逐尺寸单独渲染，不靠缩放大图。"""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = [render(s, small=s <= 32) for s in sizes]
    frames[-1].save(path, format="ICO", sizes=[(s, s) for s in sizes], append_images=frames[:-1])


def main() -> None:
    outputs: list[Path] = []

    def png(rel: str, size: int) -> None:
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        render(size).save(p, optimize=True)
        outputs.append(p)

    (ROOT / "assets/diting.svg").write_text(svg(), encoding="utf-8")
    outputs.append(ROOT / "assets/diting.svg")

    for rel in ("assets/diting.ico", "apps/desktop/assets/icon.ico", "apps/desktop/assets/icon-dark.ico"):
        ico(ROOT / rel)
        outputs.append(ROOT / rel)

    for rel in ("apps/desktop/assets/icon.png", "apps/desktop/assets/icon-dark.png",
                "apps/desktop/public/diting.png", "apps/desktop/public/diting-dark.png",
                "apps/desktop/public/apple-touch-icon.png"):
        png(rel, 256)

    # 手机端 PWA 图标（含 maskable 安全区版本）由 diting.sync.make_icons 从刚写出的
    # public/diting.png 派生，避免两个脚本各写一份同名文件。
    try:
        from diting.sync.make_icons import make_icons
    except ImportError:
        pass
    else:
        outputs.extend(make_icons())

    # 自检：圆角外透明、中心为墨底、朱砂点位置正确、16px 简化版仍有三种颜色
    big = render(256)
    assert big.getpixel((1, 1))[3] == 0, "四角应透明（圆角外）"
    inner = big.getpixel((128, int(0.9 * 256)))[:3]
    assert max(abs(a - b) for a, b in zip(inner, INK)) < 6, f"下沿内侧应为墨底 {inner}"
    dot = big.getpixel((int(CX * 256), int(CY * 256)))[:3]
    assert max(abs(a - b) for a, b in zip(dot, CINNABAR)) < 8, f"声源点颜色异常 {dot}"
    tiny = render(16, small=True).convert("RGB")
    reds = sum(1 for px in tiny.get_flattened_data() if px[0] > 150 and px[1] < 120)
    lights = sum(1 for px in tiny.get_flattened_data() if min(px) > 150)
    assert reds >= 2 and lights >= 6, f"16px 简化版可辨识度不足 red={reds} light={lights}"

    for p in outputs:
        print(f"written: {p.relative_to(ROOT)} ({p.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
