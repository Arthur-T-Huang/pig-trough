"""Turn scraped media sources into in-game content.

Given a topic and licence-filtered media sources (see sources.py), this
generates a deterministic content pack:

  <out>/<topic-slug>/
    sources.json          provenance + attribution for every source used
    content.json          the full catalog (skins, cosmetics, map elements)
    theme.json            a pig-trough theme derived from the media palettes
    include/              a spec `include` layer ready to drop into a game
      shared/ContentCatalog.json
      server/ContentShop.server.luau
      client/ContentShop.client.luau
      map/ContentProps.model.json   display models for the map elements
    README.md             how to use the pack + attribution summary

Design rule matches the rest of pig-trough: data is generated, behaviour is
hand-written. The catalog is data; ContentShop (Luau) binds behaviour to it.
Prices are in in-game Coins — creating real Robux developer products stays a
manual, reviewed step.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from pathlib import Path

from ..filetree import FileTree, sync
from ..rbx import folder, model, part
from ..spec import slugify
from ..themes import hex_to_rgb
from .palette import hex_to_rgb as hex_rgb
from .palette import luminance, saturation
from .sources import MediaSource, save_sources

LUAU_DIR = Path(__file__).parent / "luau"

RARITY_PRICES = {"common": 100, "uncommon": 250, "rare": 600, "epic": 1200, "legendary": 2500}
COSMETIC_TYPES = ("hat", "backpack", "trail", "aura", "shoulder-pet", "cape")
MAP_KINDS = ("arch", "pillar", "platform", "sign", "crystal", "statue")
PATTERNS = ("solid", "stripes", "spots", "gradient", "speckled")

_MATERIAL_KEYWORDS = (
    (("crystal", "gem", "diamond", "glass"), "Glass"),
    (("ice", "snow", "frost", "glacier"), "Ice"),
    (("lava", "magma", "volcano", "fire"), "CrackedLava"),
    (("metal", "steel", "iron", "robot", "chrome"), "Metal"),
    (("wood", "forest", "tree", "timber"), "Wood"),
    (("stone", "rock", "mountain", "cliff"), "Slate"),
    (("neon", "glow", "laser", "galaxy", "nebula"), "Neon"),
    (("sand", "desert", "beach"), "Sand"),
    (("marble", "temple", "statue"), "Marble"),
)

_STOPWORDS = {
    "file", "jpg", "jpeg", "png", "the", "a", "an", "of", "in", "on", "at", "and",
    "with", "from", "view", "image", "photo", "picture", "close", "up",
}


def _material_for(text: str) -> str:
    lowered = text.lower()
    best, best_hits = "SmoothPlastic", 0
    for keywords, material in _MATERIAL_KEYWORDS:
        hits = sum(k in lowered for k in keywords)
        if hits > best_hits:
            best, best_hits = material, hits
    return best


def _clean_name(title: str, topic: str) -> str:
    stem = re.sub(r"\.[a-z0-9]+$", "", title, flags=re.IGNORECASE)
    stem = re.sub(r"\([^)]*\)", " ", stem)
    words = [w for w in re.split(r"[^A-Za-z0-9]+", stem) if w and w.lower() not in _STOPWORDS]
    name = " ".join(words[:4]).title()
    return name or topic.title()


def _rarity(palette: list[str], rng: random.Random) -> str:
    score = sum(saturation(hex_rgb(c)) for c in palette) / max(len(palette), 1)
    score += rng.uniform(-0.08, 0.08)
    if score > 0.78:
        return "legendary"
    if score > 0.62:
        return "epic"
    if score > 0.48:
        return "rare"
    if score > 0.34:
        return "uncommon"
    return "common"


def _price(rarity: str, rng: random.Random) -> int:
    base = RARITY_PRICES[rarity]
    return int(round(base * rng.uniform(0.9, 1.15) / 10) * 10)


def _colours(palette: list[str]) -> dict:
    ranked = sorted(palette, key=lambda c: saturation(hex_rgb(c)), reverse=True)
    return {
        "primary": ranked[0],
        "secondary": ranked[1] if len(ranked) > 1 else ranked[0],
        "accent": ranked[2] if len(ranked) > 2 else ranked[-1],
    }


def aggregate_palette(sources: list[MediaSource], count: int = 8) -> list[str]:
    scores: Counter[str] = Counter()
    for source in sources:
        for i, colour in enumerate(source.palette):
            scores[colour] += max(1, 5 - i) * (0.2 + saturation(hex_rgb(colour)))
    return [colour for colour, _ in scores.most_common(count)]


def theme_from_sources(topic: str, sources: list[MediaSource]) -> dict:
    """Map the aggregate media palette onto the pig-trough theme contract."""
    palette = aggregate_palette(sources)
    by_light = sorted(palette, key=lambda c: luminance(hex_rgb(c)))
    by_sat = sorted(palette, key=lambda c: saturation(hex_rgb(c)), reverse=True)
    ground, primary = by_light[0], by_light[len(by_light) // 3]
    secondary = by_light[len(by_light) // 2]
    accent = by_sat[0]
    hazard = next((c for c in by_sat if c not in (ground, accent)), by_sat[-1])
    goal = by_light[-1]
    checkpoint = next((c for c in by_sat if c not in (accent, hazard)), accent)
    slug = slugify(topic)
    return {
        "name": f"content-{slug}",
        "displayName": topic.title(),
        "palette": {
            "ground": ground,
            "primary": primary,
            "secondary": secondary,
            "accent": accent,
            "hazard": hazard,
            "checkpoint": checkpoint,
            "goal": goal,
        },
        "materials": {
            "ground": _material_for(topic),
            "platform": "Slate",
            "accent": "Neon",
            "hazard": "CrackedLava",
            "checkpoint": "SmoothPlastic",
            "goal": "Neon",
            "truss": "Metal",
        },
        "lighting": {
            "ClockTime": 14,
            "Brightness": 2,
            "Ambient": secondary,
            "OutdoorAmbient": primary,
            "FogColor": secondary,
            "FogStart": 0,
            "FogEnd": 900,
        },
        "atmosphere": {"Density": 0.3, "Haze": 1.5, "Color": accent, "Decay": ground, "Glare": 0.2},
        "flavor": {
            "title": topic.title(),
            "intro": f"Explore the {topic}!",
            "hazardName": "Hazard",
            "collectible": "Coins",
            "finishText": "YOU WIN!",
        },
        "provenance": {
            "topic": topic,
            "sources": [
                {"title": s.title, "pageUrl": s.page_url, "license": s.license, "author": s.author}
                for s in sources
            ],
        },
    }


def _item_base(kind: str, index: int, topic: str, source: MediaSource, rng: random.Random) -> dict:
    rarity = _rarity(source.palette, rng)
    return {
        "id": f"{slugify(topic)}-{kind}-{index + 1}",
        "kind": kind,
        "name": f"{_clean_name(source.title, topic)} {kind.title()}",
        "rarity": rarity,
        "priceCoins": _price(rarity, rng),
        "purchasable": True,
        "colors": _colours(source.palette),
        "material": _material_for(f"{topic} {source.title} {source.description}"),
        "sourceId": source.id,
        "attribution": {"title": source.title, "author": source.author, "license": source.license, "pageUrl": source.page_url},
    }


def build_catalog(topic: str, sources: list[MediaSource], seed: int = 0) -> dict:
    if not sources:
        raise ValueError("no media sources to generate content from")
    rng = random.Random(f"{seed}:{slugify(topic)}")
    skins, cosmetics, map_elements = [], [], []
    for i, source in enumerate(sources[:8]):
        skin = _item_base("skin", i, topic, source, rng)
        skin["pattern"] = PATTERNS[i % len(PATTERNS)]
        skins.append(skin)

        cosmetic = _item_base("cosmetic", i, topic, source, rng)
        cosmetic["cosmeticType"] = COSMETIC_TYPES[i % len(COSMETIC_TYPES)]
        cosmetic["geometry"] = {
            "shape": ("block", "sphere", "cylinder", "wedge")[i % 4],
            "size": [round(rng.uniform(0.8, 1.6), 2), round(rng.uniform(0.5, 1.2), 2), round(rng.uniform(0.8, 1.6), 2)],
            "attachment": "HumanoidRootPart",
        }
        cosmetics.append(cosmetic)

        element = _item_base("map-element", i, topic, source, rng)
        element["elementKind"] = MAP_KINDS[i % len(MAP_KINDS)]
        element["geometry"] = {
            "size": [round(rng.uniform(3, 7), 2), round(rng.uniform(3, 9), 2), round(rng.uniform(3, 7), 2)],
        }
        map_elements.append(element)
    for section in (skins, cosmetics, map_elements):
        seen: Counter[str] = Counter()
        for item in section:
            seen[item["name"]] += 1
            if seen[item["name"]] > 1:
                item["name"] = f"{item['name']} {'II III IV V'.split()[seen[item['name']] - 2]}"
    return {
        "topic": topic,
        "slug": slugify(topic),
        "seed": seed,
        "palette": aggregate_palette(sources),
        "skins": skins,
        "cosmetics": cosmetics,
        "mapElements": map_elements,
    }


def _props_model(catalog: dict):
    """Display/placeable models for the map elements, in a row for review."""
    props = []
    for i, element in enumerate(catalog["mapElements"]):
        size = element["geometry"]["size"]
        x = i * 12
        colours = element["colors"]
        children = [
            part(
                "Base", (size[0], 1, size[2]), (x, 0.5, 0),
                hex_to_rgb(colours["secondary"]), "Slate",
            ),
            part(
                "Body", (size[0] * 0.7, size[1], size[2] * 0.7), (x, 1 + size[1] / 2, 0),
                hex_to_rgb(colours["primary"]), element["material"],
            ),
            part(
                "Accent", (size[0] * 0.4, 0.6, size[2] * 0.4), (x, 1 + size[1] + 0.3, 0),
                hex_to_rgb(colours["accent"]), "Neon",
            ),
        ]
        props.append(
            model(
                element["id"],
                *children,
            )
        )
        props[-1].tags = ["ContentProp"]
        props[-1].attributes = {
            "ContentId": element["id"],
            "ElementKind": element["elementKind"],
            "PriceCoins": element["priceCoins"],
        }
    return folder("ContentProps", *props)


def _readme(topic: str, catalog: dict, sources: list[MediaSource]) -> str:
    lines = [
        f"# Content pack: {topic}",
        "",
        f"Generated from {len(sources)} freely licensed media sources. "
        f"Contains {len(catalog['skins'])} purchasable skins, "
        f"{len(catalog['cosmetics'])} cosmetics and {len(catalog['mapElements'])} map elements "
        "(prices in in-game Coins).",
        "",
        "## Use it",
        "",
        "1. Copy `theme.json` into `themes/` to use the derived palette as a game theme.",
        "2. Add this pack's `include/` directory to a game spec's `include` list; "
        "the shop UI, purchase validation and map props sync in with Rojo.",
        "3. Review before publishing: check names/prices, and keep the attribution below.",
        "",
        "## Attribution",
        "",
    ]
    for s in sources:
        lines.append(f"- [{s.title}]({s.page_url}) by {s.author}, {s.license}")
    lines.append("")
    return "\n".join(lines)


def write_content_pack(topic: str, sources: list[MediaSource], out_root: Path, seed: int = 0, force: bool = False) -> Path:
    """Generate and write a content pack; returns the pack directory."""
    catalog = build_catalog(topic, sources, seed)
    theme = theme_from_sources(topic, sources)
    tree = FileTree()
    tree.add_json("content.json", catalog)
    tree.add_json("theme.json", theme)
    tree.add_json("include/shared/ContentCatalog.json", catalog)
    tree.add_model("include/map/ContentProps.model.json", _props_model(catalog))
    for sub in ("server", "client"):
        for file in sorted((LUAU_DIR / sub).glob("*.luau")):
            tree.add(f"include/{sub}/{file.name}", file.read_bytes())
    tree.add("README.md", _readme(topic, catalog, sources))
    out = Path(out_root) / slugify(topic)
    sync(tree, out, force=force)
    save_sources(sources, out / "sources.json")
    return out
