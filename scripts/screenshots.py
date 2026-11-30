"""Regenerate the README screenshots from the demo data (never from real data).

    .venv/bin/python scripts/demo_seed.py /tmp/larder-demo
    LARDER_ENV=/dev/null LARDER_PAPRIKA_ENV=/dev/null LARDER_DEMO=1 LARDER_DATA=/tmp/larder-demo LARDER_PORT=8919 .venv/bin/python -m larder.server &
    python scripts/screenshots.py http://127.0.0.1:8919/        # needs playwright; PLAYWRIGHT_CHROMIUM=<path> to pick a browser
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8919/"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM") or None)
        for scheme in ("dark", "light"):
            pg = b.new_context(viewport={"width": 1440, "height": 860}, device_scale_factor=1, color_scheme=scheme).new_page()
            pg.goto(URL); pg.wait_for_selector(".card"); pg.wait_for_timeout(600)
            pg.screenshot(path=str(OUT / f"split-{scheme}.png"))
            if scheme == "dark":
                pg.locator('[data-name]').filter(has_text="spinach").first.click(); pg.wait_for_timeout(400)
                pg.screenshot(path=str(OUT / "linked-selection.png"))
                pg.locator("[data-clear-sel]").click()
                pg.locator(".card").filter(has_text="Black Bean Tacos").first.click(); pg.wait_for_selector("#detailPane h2"); pg.wait_for_timeout(400)
                pg.screenshot(path=str(OUT / "recipe-detail.png"))
                pg.locator("[data-close]").first.click()
                pg.click("#listBtn"); pg.wait_for_selector("#drawer h2"); pg.wait_for_timeout(300)
                pg.screenshot(path=str(OUT / "shopping-list.png"))
        m = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, color_scheme="dark").new_page()
        m.goto(URL); m.wait_for_selector(".card"); m.wait_for_timeout(400)
        m.screenshot(path=str(OUT / "phone-recipes.png"))
        m.click("[data-layout=pantry]"); m.wait_for_selector(".item"); m.wait_for_timeout(300)
        m.screenshot(path=str(OUT / "phone-pantry.png"))
        b.close()
    print("wrote", sorted(x.name for x in OUT.iterdir()))


if __name__ == "__main__":
    main()
