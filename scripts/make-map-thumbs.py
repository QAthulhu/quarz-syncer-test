"""Build-time only: make light copies of big map images so map thumbnails load fast.

For every zoommap block in content/**/*.md whose base image is bigger than
MIN_BYTES, this writes "<image>.thumb.webp" next to it (same pixel size, lower
quality, so markers and zoom stay identical) and points the map block at it.
Nothing is committed: it only changes the copy of the files on the build runner.
The full image is still published, and the map swaps to it when it is opened.
"""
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


for md in CONTENT.rglob("*.md"):
    text = md.read_text(encoding="utf-8")
    if "```zoommap" not in text:
        continue
    new = FENCE.sub(fix_block, text.replace("\r\n", "\n"))
    if new != text:
        md.write_text(new, encoding="utf-8")
        print(f"updated {md}")
