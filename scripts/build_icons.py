"""Extract the icons Larder uses from the Fluent Emoji Flat set into ui/icons/*.svg (committed, so the app has no runtime CDN).

    .venv/bin/python scripts/build_icons.py

Source: @iconify-json/fluent-emoji-flat (Microsoft Fluent Emoji, MIT). Fails loudly if icons.py names an icon the set lacks.
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from larder.icons import all_names  # noqa: E402

URL = "https://cdn.jsdelivr.net/npm/@iconify-json/fluent-emoji-flat/icons.json"
OUT = ROOT / "ui" / "icons"


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    data = json.loads(src.read_text()) if src else json.load(urllib.request.urlopen(URL, timeout=60))
    icons, aliases = data["icons"], data.get("aliases", {})
    w, h = data.get("width", 32), data.get("height", 32)
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in sorted(all_names()):
        ic = icons.get(name) or (icons.get(aliases[name]["parent"]) if name in aliases else None)
        if not ic:
            missing.append(name)
            continue
        (OUT / f"{name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ic.get("width", w)} {ic.get("height", h)}">{ic["body"]}</svg>\n')
    (OUT / "LICENSE.md").write_text(
        "# Icon attribution\n\nIcons are from **Fluent Emoji Flat** by Microsoft, distributed via Iconify (`@iconify-json/fluent-emoji-flat`).\n"
        "License: MIT. Copyright (c) Microsoft Corporation. https://github.com/microsoft/fluentui-emoji\n\n"
        "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files "
        "(the \"Software\"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, "
        "publish, distribute, sublicense, and/or sell copies of the Software, subject to the above copyright notice and this permission notice "
        "being included in all copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND.\n")
    if missing:
        sys.exit(f"icon names not in the set: {missing}")
    print(f"wrote {len(all_names())} icons to {OUT}")


if __name__ == "__main__":
    main()
