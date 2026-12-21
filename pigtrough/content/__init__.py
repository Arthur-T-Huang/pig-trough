"""Content generation pipeline: topic -> scraped media -> in-game content.

    pigtrough content "deep sea" --limit 12 --out content

Scrapes freely licensed pictures/media for the topic (Wikimedia Commons),
extracts colour palettes, and generates purchasable skins, cosmetics and map
elements plus a matching theme, as a pack that drops into a game spec's
`include` layer. See generate.py for the pack layout.
"""

from .generate import build_catalog, theme_from_sources, write_content_pack
from .sources import MediaSource, WikimediaCommonsSource, load_sources, save_sources, scrape_topic

__all__ = [
    "MediaSource",
    "WikimediaCommonsSource",
    "build_catalog",
    "load_sources",
    "save_sources",
    "scrape_topic",
    "theme_from_sources",
    "write_content_pack",
]
