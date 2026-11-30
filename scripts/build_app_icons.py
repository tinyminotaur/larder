"""Render the installable-app icons (PNG) from the Fluent Emoji jar on a rounded tile. Needs playwright.

    python scripts/build_app_icons.py          # PLAYWRIGHT_CHROMIUM=<path> to pick a browser
"""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

UI = Path(__file__).resolve().parent.parent / "ui"
JAR = (UI / "icons" / "jar.svg").read_text()
LEAF = (UI / "icons" / "leafy-green.svg").read_text()
CARROT = (UI / "icons" / "carrot.svg").read_text()


def _svg(src: str, px: float) -> str:
    return src.replace("<svg ", f'<svg width="{px}" height="{px}" ', 1)


def page(size: int, maskable: bool) -> str:
    pad = 0.18 if maskable else 0.1                    # maskable icons keep their art inside the safe zone
    radius = 0 if maskable else size * 0.22
    box = size * (1 - 2 * pad)
    sh = f"drop-shadow(0 {size * 0.015}px {size * 0.025}px rgba(0,0,0,.35))"
    return f"""<html><body style="margin:0;background:transparent">
      <div style="width:{size}px;height:{size}px;border-radius:{radius}px;display:grid;place-items:center;
        background:radial-gradient(circle at 30% 25%,#5fb08a,#2f855a 55%,#1f5c3e)">
        <div style="position:relative;width:{box}px;height:{box}px">
          <div style="position:absolute;left:{box * .02}px;top:{box * .02}px;transform:rotate(-14deg);filter:{sh}">{_svg(LEAF, box * .5)}</div>
          <div style="position:absolute;left:{box * .2}px;top:{box * .16}px;filter:{sh}">{_svg(JAR, box * .66)}</div>
          <div style="position:absolute;right:{box * .0}px;bottom:{box * .02}px;transform:rotate(8deg);filter:{sh}">{_svg(CARROT, box * .46)}</div>
        </div>
      </div></body></html>"""


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM") or None)
        for name, size, mask in (("180", 180, False), ("192", 192, False), ("512", 512, False), ("maskable-512", 512, True)):
            pg = b.new_page(viewport={"width": size, "height": size})
            pg.set_content(page(size, mask))
            pg.screenshot(path=str(UI / f"app-icon-{name}.png"), omit_background=True)
        b.close()
    print("wrote", sorted(x.name for x in UI.glob("app-icon-*.png")))


if __name__ == "__main__":
    main()
