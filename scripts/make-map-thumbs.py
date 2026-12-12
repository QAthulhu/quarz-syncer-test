"""Build-time only: make light copies of big map images so map thumbnails load fast.

For every zoommap block in content/**/*.md whose base image is bigger than
MIN_BYTES, this writes "<image>.thumb.webp" next to it (same pixel size, lower
quality, so markers and zoom stay identical) and points the map block at it.
Nothing is committed: it only changes the copy of the files on the build runner.
The full image is still published, and the map swaps to it when it is opened.

It also fixes images inside baked Fantasy Statblocks: Obsidian saved their
address as app://...The%20Black%20Lands/<path>, which a website cannot load.
Those are rewritten to the published address (with the original file name as a
fallback). Block ids that sit alone on a line (for example "^statblock" after
a statblock) would show up as visible text, so they become invisible anchors.
This runs over every note on every build; notes in the repo are never changed.
"""
from urllib.parse import quote, unquote
import hashlib
import os
import re
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

Image.MAX_IMAGE_PIXELS = None
CONTENT = Path(sys.argv[1] if len(sys.argv) > 1 else "content")
CACHE = Path(os.environ.get("THUMB_CACHE", ".thumb-cache"))  # kept between builds by the workflow
MIN_BYTES = 1_500_000
QUALITY = 50
EXT = r"(?:webp|png|jpe?g)"
FENCE = re.compile(r"(```zoommap\n)(.*?)(\n```)", re.S)
LINE = re.compile(r"^(\s*-?\s*path:\s*)(.+?\." + EXT + r")(\s*)$", re.I | re.M)


def digest(src: Path) -> str:
    h = hashlib.sha1()
    with open(src, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:20] + f"-q{QUALITY}.webp"


def render(job):
    """Make one light copy. Runs in a worker process."""
    src, dst, cached = job
    try:
        im = Image.open(src)
        im.load()
        if max(im.size) > 16383:
            return src, False, "too big for webp"
        has_alpha = im.mode in ("RGBA", "LA") or "transparency" in im.info
        im = im.convert("RGBA" if has_alpha else "RGB")
        im.save(cached, "WEBP", quality=QUALITY, method=4)
        shutil.copyfile(cached, dst)
        return src, True, f"{Path(src).stat().st_size/1e6:.1f} MB -> {Path(dst).stat().st_size/1e6:.1f} MB"
    except Exception as e:  # never fail the build because of a thumbnail
        return src, False, str(e)


READY = {}  # source image -> True when its light copy is in place


def plan(src: Path, dst: Path, jobs: dict):
    """Use the cached copy if the image is unchanged, otherwise queue it."""
    if src in READY or src in jobs:
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / digest(src)
    if cached.exists():
        shutil.copyfile(cached, dst)
        READY[src] = True
        print(f"cached {src.name}")
    else:
        jobs[src] = (str(src), str(dst), str(cached))


def fix_block(m):
    def fix_line(l):
        rel = l.group(2).strip().strip("'\"")
        src = CONTENT / rel
        if rel.endswith(".thumb.webp") or not src.is_file() or src.stat().st_size < MIN_BYTES:
            return l.group(0)
        if not READY.get(src):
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


BLOCK_ID = re.compile(r"^\^([A-Za-z0-9_-]+)[ \t]*$")


def hide_block_ids(text):
    """Turn a lone '^id' line into an invisible anchor (skips code blocks)."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else BLOCK_ID.match(line)
        out.append(f'<span id="^{m.group(1)}"></span>' if m else line)
    return "\n".join(out)


GALLERY_TAG = (
    '<img src="x" alt="" style="display:none" onerror="' + "(function(){if(window.glb){return;}window.glb=1;var o=null,L=[],i=0;function show(){o.classList.remove('gl-full');o.querySelector('img').src=L[i].src;o.querySelector('.gl-open').href=L[i].src;var a=L[i].getAttribute('alt')||'';o.querySelector('.gl-cap').textContent=(a.indexOf('/')<0&&a.indexOf('.')<0)?a:'';}function close(){if(o){o.remove();o=null;}}function go(d){i=(i+d+L.length)%L.length;show();}function mk(t,c,x){var e=document.createElement(t);e.className=c;if(x){e.textContent=x;}return e;}document.addEventListener('click',function(e){var t=e.target;if(o){if(t.classList&&t.classList.contains('gl-nav')){go(t.classList.contains('gl-prev')?-1:1);return;}if(t.classList&&t.classList.contains('gl-x')){close();return;}if(t.tagName==='A'){return;}if(t.tagName==='IMG'){o.classList.toggle('gl-full');return;}if(t.classList&&t.classList.contains('gl-cap')){return;}close();return;}if(t.tagName!=='IMG'||!t.closest){return;}var g=t.closest('.callout[data-callout=gallery]');if(!g){return;}L=[].slice.call(g.querySelectorAll('img'));i=L.indexOf(t);o=mk('div','gl-over');o.appendChild(mk('button','gl-nav gl-prev','‹'));o.appendChild(document.createElement('img'));o.appendChild(mk('button','gl-nav gl-next','›'));o.appendChild(mk('div','gl-cap'));var a=mk('a','gl-open','Open original');a.target='_blank';a.rel='noopener';o.appendChild(a);o.appendChild(mk('button','gl-x','✕'));document.body.appendChild(o);show();});document.addEventListener('keydown',function(e){if(!o){return;}if(e.key==='Escape'){close();}if(e.key==='ArrowLeft'){go(-1);}if(e.key==='ArrowRight'){go(1);}});document.addEventListener('nav',close);})();" + '">'
)


def add_gallery_viewer(text):
    """Notes with a [!gallery] callout get a click-to-enlarge viewer."""
    if "[!gallery" in text and "window.glb" not in text:
        return text.rstrip("\n") + "\n\n" + GALLERY_TAG + "\n"
    return text


SW_JS = (
    "function sw(r){var im=r.querySelector('.zm-image');var s=im&&im.getAttribute('src')||'';"
    "if(!/\\.thumb\\.webp(\\?.*)?$/.test(s)){return;}var f=s.replace(/\\.thumb\\.webp(\\?.*)?$/,'');"
    "var p=new Image();p.onload=function(){im.onload=null;im.src=f;};p.src=f;}"
)


def patch_map_script(text):
    """Keeps every note's map script up to date, so old notes need no manual edits."""
    if "function open(r){cur=r;" not in text:
        return text
    # smaller screens open the map less zoomed in
    text = text.replace("var T=0.45;", "var T=Math.min(0.45,Math.max(0.15,innerWidth/1500));")
    # open the full-size image when a light copy is shown
    if "function sw(" not in text:
        text = text.replace("function open(r){cur=r;", SW_JS + "function open(r){sw(r);cur=r;")
    return text


WIKI = re.compile(r"\[\[[^\]\n]*\]\]")


def fix_table_links(text):
    """In table rows, escape the '|' inside [[path|alias]] so it doesn't split the cell."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        body = line.lstrip("> ")
        if not fenced and "[[" in body and "|" in WIKI.sub("", body):
            line = WIKI.sub(lambda m: re.sub(r"(?<!\\)\|", r"\\|", m.group(0)), line)
        out.append(line)
    return "\n".join(out)


def candidates(text):
    """Map base images in zoommap blocks that are big enough to need a light copy."""
    for block in FENCE.finditer(text):
        for line in LINE.finditer(block.group(2)):
            rel = line.group(2).strip().strip("'\"")
            src = CONTENT / rel
            if not rel.endswith(".thumb.webp") and src.is_file() and src.stat().st_size >= MIN_BYTES:
                yield src


def main():
    notes = {}
    for md in CONTENT.rglob("*.md"):
        text = md.read_text(encoding="utf-8").replace("\r\n", "\n")
        if "```zoommap" in text or "app://" in text or "\n^" in text or "[!gallery" in text or "function open(r){cur=r;" in text or "[[" in text:
            notes[md] = text

    # pass 1: find every big map image, reuse cached copies, make the missing ones
    jobs = {}
    for text in notes.values():
        for src in candidates(text):
            plan(src, src.with_name(src.name + ".thumb.webp"), jobs)
    if jobs:
        with ProcessPoolExecutor(max_workers=min(3, len(jobs))) as pool:
            for src, ok, info in pool.map(render, jobs.values()):
                READY[Path(src)] = ok
                print(f"thumb {Path(src).name}: {info}" if ok else f"skip {src}: {info}")

    # the map plugin takes the image from the markers file ("bases"/"activeBase"),
    # so point those at the light copies too
    for src, ok in list(READY.items()):
        if not ok:
            continue
        rel = Path(src).relative_to(CONTENT).as_posix()
        for js in CONTENT.rglob("*.json"):
            try:
                body = js.read_text(encoding="utf-8")
            except Exception:
                continue
            old = f'"{rel}"'
            if old in body:
                js.write_text(body.replace(old, f'"{rel}.thumb.webp"'), encoding="utf-8")
                print(f"updated {js}")

    # pass 2: point the notes at the light copies and fix statblock images
    for md, text in notes.items():
        new = text
        if "```zoommap" in new:
            new = FENCE.sub(fix_block, new)
        if "app://" in new:
            new = APP_SRC.sub(fix_app_src, new)
        if "\n^" in new:
            new = hide_block_ids(new)
        new = add_gallery_viewer(new)
        new = patch_map_script(new)
        new = fix_table_links(new)
        if new != text:
            md.write_text(new, encoding="utf-8")
            print(f"updated {md}")


if __name__ == "__main__":
    main()
