import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from pigtrough.builder import build_game
from pigtrough.content import build_catalog, theme_from_sources, write_content_pack
from pigtrough.content.palette import palette_from_image, palette_from_text
from pigtrough.content.sources import MediaSource, license_allowed, parse_commons_response
from pigtrough.spec import GameSpec
from pigtrough.themes import load_theme_file
from pigtrough.validate import validate_tree


def make_png(width=4, height=2, colour=(200, 40, 40)):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def source(index=1, title="Crystal Cave.jpg", palette=None):
    return MediaSource(
        id=f"commons-{index}",
        title=title,
        page_url=f"https://commons.wikimedia.org/wiki/File:{title}",
        image_url="https://upload.wikimedia.org/example.jpg",
        license="CC BY 4.0",
        author="Jane Doe",
        description=f"Media of {title}",
        palette=palette or ["#7a2fd0", "#2fd0c8", "#f0e6ff", "#1c1030", "#ff9a3c"],
        palette_source="image",
    )


class Licences(unittest.TestCase):
    def test_only_free_licences_allowed(self):
        for ok in ("CC0", "Public domain", "CC BY 4.0", "CC BY-SA 3.0"):
            self.assertTrue(license_allowed(ok), ok)
        for bad in ("CC BY-NC 4.0", "CC BY-ND 4.0", "All rights reserved", "", "GFDL"):
            self.assertFalse(license_allowed(bad), bad)

    def test_commons_response_is_filtered_and_attributed(self):
        def page(page_id, title, licence):
            return {
                "pageid": page_id,
                "title": f"File:{title}",
                "imageinfo": [{
                    "mime": "image/jpeg",
                    "url": "https://upload.wikimedia.org/x.jpg",
                    "thumburl": "https://upload.wikimedia.org/thumb/x.jpg",
                    "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{title}",
                    "width": 800,
                    "height": 600,
                    "extmetadata": {
                        "LicenseShortName": {"value": licence},
                        "Artist": {"value": '<a href="https://example.com">Jane Doe</a>'},
                        "ImageDescription": {"value": "A <b>crystal</b> cave"},
                    },
                }],
            }

        data = {"query": {"pages": {"1": page(1, "Cave.jpg", "CC BY 4.0"), "2": page(2, "Brand.jpg", "CC BY-NC 4.0")}}}
        sources = parse_commons_response(data)
        self.assertEqual([s.title for s in sources], ["Cave.jpg"])
        self.assertEqual(sources[0].author, "Jane Doe")
        self.assertEqual(sources[0].description, "A crystal cave")


class Palette(unittest.TestCase):
    def test_png_palette_extraction(self):
        palette = palette_from_image(make_png(colour=(200, 40, 40)))
        self.assertTrue(palette)
        r, g, b = (int(palette[0][i : i + 2], 16) for i in (1, 3, 5))
        self.assertGreater(r, g + 60)
        self.assertGreater(r, b + 60)

    def test_text_fallback_is_deterministic(self):
        self.assertEqual(palette_from_text("deep sea jellyfish"), palette_from_text("deep sea jellyfish"))
        self.assertEqual(len(palette_from_text("deep sea jellyfish")), 5)


class Generation(unittest.TestCase):
    def setUp(self):
        self.sources = [source(1), source(2, "Ice Glacier.png"), source(3, "Neon Galaxy.jpg")]

    def test_catalog_has_purchasable_items_with_attribution(self):
        catalog = build_catalog("crystal cave", self.sources, seed=7)
        for section in ("skins", "cosmetics", "mapElements"):
            self.assertEqual(len(catalog[section]), 3)
            for item in catalog[section]:
                self.assertTrue(item["purchasable"])
                self.assertGreater(item["priceCoins"], 0)
                self.assertIn(item["rarity"], ("common", "uncommon", "rare", "epic", "legendary"))
                self.assertEqual(item["attribution"]["license"], "CC BY 4.0")
        self.assertEqual(catalog["skins"][0]["material"], "Glass")  # crystal keyword
        self.assertEqual(catalog["cosmetics"][1]["material"], "Ice")  # glacier keyword

    def test_generation_is_deterministic(self):
        self.assertEqual(
            build_catalog("crystal cave", self.sources, seed=7),
            build_catalog("crystal cave", self.sources, seed=7),
        )

    def test_theme_satisfies_theme_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "theme.json"
            path.write_text(json.dumps(theme_from_sources("crystal cave", self.sources)), "utf-8")
            theme = load_theme_file(path)
            self.assertEqual(theme.name, "content-crystal-cave")

    def test_pack_writes_and_drops_into_a_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = write_content_pack("crystal cave", self.sources, Path(tmp), seed=7)
            for rel in (
                "content.json", "theme.json", "sources.json", "README.md",
                "include/shared/ContentCatalog.json",
                "include/server/ContentShop.server.luau",
                "include/client/ContentShop.client.luau",
                "include/map/ContentProps.model.json",
            ):
                self.assertTrue((out / rel).is_file(), rel)
            self.assertIn("Jane Doe", (out / "README.md").read_text("utf-8"))

            spec = GameSpec(slug="test", name="Test", genre="obby", theme="volcano", seed=1)
            spec.include = [out / "include"]
            tree = build_game(spec)
            self.assertEqual(validate_tree(tree), [])
            self.assertIn("src/shared/ContentCatalog.json", tree)
            self.assertIn("src/server/ContentShop.server.luau", tree)
            self.assertIn("src/map/ContentProps.model.json", tree)


if __name__ == "__main__":
    unittest.main()
