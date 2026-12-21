"""Media scraping adapters for the content pipeline.

The first adapter is Wikimedia Commons: it has a public API, no key, and —
critically for content that ends up in a published game — machine-readable
licence metadata. Only freely licensed media (CC0 / public domain / CC BY /
CC BY-SA) is kept, and attribution travels with every source so generated
packs can credit creators. Other adapters can implement the same
``search(topic, limit) -> list[MediaSource]`` shape.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .palette import palette_from_image, palette_from_text

USER_AGENT = "pigtrough-content/0.1 (automated Roblox content pipeline)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
MAX_IMAGE_BYTES = 2_000_000

_ALLOWED_LICENSE = re.compile(r"^(cc0|public domain|cc by(-sa)?( \d\.\d)?)$", re.IGNORECASE)


@dataclass
class MediaSource:
    id: str
    title: str
    page_url: str
    image_url: str
    thumbnail_url: str = ""
    license: str = ""
    author: str = ""
    description: str = ""
    width: int = 0
    height: int = 0
    palette: list[str] = field(default_factory=list)
    palette_source: str = ""  # "image" | "metadata-fallback"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "MediaSource":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


def license_allowed(license_name: str) -> bool:
    """Free licences only: no NC/ND variants, nothing unknown."""
    return bool(_ALLOWED_LICENSE.match((license_name or "").strip()))


def _strip_html(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _meta(extmetadata: dict, key: str) -> str:
    entry = extmetadata.get(key) or {}
    return _strip_html(str(entry.get("value", "")))


def parse_commons_response(data: dict) -> list[MediaSource]:
    """Turn a Commons API response into licence-filtered sources."""
    pages = (data.get("query") or {}).get("pages") or {}
    sources = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        if not str(info.get("mime", "")).startswith("image/"):
            continue
        ext = info.get("extmetadata") or {}
        license_name = _meta(ext, "LicenseShortName")
        if not license_allowed(license_name):
            continue
        title = str(page.get("title", "")).removeprefix("File:")
        sources.append(
            MediaSource(
                id=f"commons-{page.get('pageid', len(sources))}",
                title=title,
                page_url=info.get("descriptionurl", ""),
                image_url=info.get("url", ""),
                thumbnail_url=info.get("thumburl", ""),
                license=license_name,
                author=_meta(ext, "Artist") or "Unknown author",
                description=_meta(ext, "ImageDescription")[:500],
                width=int(info.get("width") or 0),
                height=int(info.get("height") or 0),
            )
        )
    return sources


def _fetch_bytes(url: str, timeout: float = 20) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(MAX_IMAGE_BYTES + 1)[:MAX_IMAGE_BYTES]


def _fetch_json(url: str, params: dict, timeout: float = 20) -> dict:
    full = f"{url}?{urllib.parse.urlencode(params)}"
    return json.loads(_fetch_bytes(full, timeout).decode("utf-8"))


class WikimediaCommonsSource:
    """Search Wikimedia Commons for freely licensed images of a topic."""

    name = "wikimedia-commons"

    def __init__(self, fetch_json=_fetch_json, fetch_bytes=_fetch_bytes, delay: float = 0.2):
        self._fetch_json = fetch_json
        self._fetch_bytes = fetch_bytes
        self.delay = delay

    def search(self, topic: str, limit: int = 12) -> list[MediaSource]:
        data = self._fetch_json(
            COMMONS_API,
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {topic}",
                "gsrnamespace": 6,
                "gsrlimit": min(max(limit * 3, limit), 50),
                "prop": "imageinfo",
                "iiprop": "url|extmetadata|mime|size",
                "iiurlwidth": 320,
                "format": "json",
            },
        )
        return parse_commons_response(data)[:limit]

    def enrich_palette(self, source: MediaSource, topic: str) -> MediaSource:
        """Download the thumbnail and extract colours; fall back to metadata."""
        url = source.thumbnail_url or source.image_url
        if url:
            try:
                source.palette = palette_from_image(self._fetch_bytes(url))
                source.palette_source = "image"
                return source
            except Exception:
                pass
        source.palette = palette_from_text(f"{topic} {source.title} {source.description}")
        source.palette_source = "metadata-fallback"
        return source


def scrape_topic(topic: str, limit: int = 12, adapter: WikimediaCommonsSource | None = None) -> list[MediaSource]:
    """Find media for a topic and attach a colour palette to each source."""
    adapter = adapter or WikimediaCommonsSource()
    sources = adapter.search(topic, limit)
    for source in sources:
        adapter.enrich_palette(source, topic)
        if adapter.delay:
            time.sleep(adapter.delay)
    return sources


def save_sources(sources: list[MediaSource], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([s.to_dict() for s in sources], indent=2) + "\n", "utf-8")
    return path


def load_sources(path: Path) -> list[MediaSource]:
    data = json.loads(Path(path).read_text("utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a JSON list of media sources")
    sources = [MediaSource.from_dict(item) for item in data]
    for source in sources:
        if not source.palette:
            source.palette = palette_from_text(f"{source.title} {source.description}")
            source.palette_source = "metadata-fallback"
    return sources
