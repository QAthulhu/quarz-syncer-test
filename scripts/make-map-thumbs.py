"""Build-time only: make light copies of big map images so map thumbnails load fast.

For every zoommap block in content/**/*.md whose base image is bigger than
MIN_BYTES, this writes "<image>.thumb.webp" next to it (same pixel size, lower
quality, so markers and zoom stay identical) and points the map block at it.
Nothing is committed: it only changes the copy of the files on the build runner.
The full image is still published, and the map swaps to it when it is opened.

It also fixes images inside baked Fantasy Statblocks: Obsidian saved their
address as app://...The%20Black%20Lands/<path>, which a website cannot load.
Those are rewritten to the published address (with the original file name as a
fallback). This runs over every note on every build; notes in the repo are
never changed.
"""
from urllib.parse import quote, unquote
import os
import re
import sys
from pathlib import Path

from PIL import Image

Image.MAX_IMAGE_PIXELS = None
CONTENT = Path(sys.argv[1] if len(sys.argv) > 1 else "content")
MIN_BYTES = 1_500_000
QUALITY = 50
EXT = r"(?:webp|png|jpe?g)"
FENCE = re.compile(r"(```zoommap\n)(.*?)(\n```)", re.S)
LINE = re.compile(r"^(\s*-?\s*path:\s*)(.+?\." + EXT + r")(\s*)$", re.I | re.M)


def make_thumb(src: Path, dst: Path) -> bool:
    if dst.exists():
        return True
    try:
        im = Image.open(src)
        im.load()
        if max(im.size) > 16383:
            print(f"skip (too big for webp): {src}")
            return False
        has_alpha = im.mode in ("RGBA", "LA") or "transparency" in im.info
        im = im.convert("RGBA" if has_alpha else "RGB")
        im.save(dst, "WEBP", quality=QUALITY, method=4)
        print(f"thumb {src.name}: {src.stat().st_size/1e6:.1f} MB -> {dst.stat().st_size/1e6:.1f} MB")
        return True
    except Exception as e:  # never fail the build because of a thumbnail
        print(f"skip ({e}): {src}")
        return False


def fix_block(m):
    def fix_line(l):
        rel = l.group(2).strip().strip("'\"")
        src = CONTENT / rel
        if rel.endswith(".thumb.webp") or not src.is_file() or src.stat().st_size < MIN_BYTES:
            return l.group(0)
        dst = src.with_name(src.name + ".thumb.webp")
        if not make_thumb(src, dst):
            return l.group(0)
        return l.group(1) + rel + ".thumb.webp" + l.group(3)

    return m.group(1) + LINE.sub(fix_line, m.group(2)) + m.group(3)


def base_path() -> str:
    try:
        for line in Path("quartz.config.yaml").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("baseUrl:"):
                url = line.split(":", 1)[1].strip().strip("'\"")
                url = re.sub(r"^https?://", "", url)
                return "/" + url.split("/", 1)[1].strip("/") if "/" in url else ""
    except Exception:
        pass
    return ""


BASE = base_path()
APP_SRC = re.compile(r'src="app://[^"]*?The%20Black%20Lands/([^"?]*)(?:\?[^"]*)?"')


def fix_app_src(m):
    rel = unquote(m.group(1))
    slug = "/".join(seg.lower().replace(" ", "-") for seg in rel.split("/"))
    first = f"/{quote(slug, safe='/-_.~\'')}"  # Quartz turns this into a page-relative link
    orig = f"{BASE}/{quote(rel, safe='/-_.~\'')}"
    return f'src="{first}" onerror="this.onerror=null;this.src=\'{orig}\'"'


for md in CONTENT.rglob("*.md"):
    text = md.read_text(encoding="utf-8")
    new = text.replace("\r\n", "\n")
    if "```zoommap" in new:
        new = FENCE.sub(fix_block, new)
    if "app://" in new:
        new = APP_SRC.sub(fix_app_src, new)
    if new != text:
        md.write_text(new, encoding="utf-8")
        print(f"updated {md}")
