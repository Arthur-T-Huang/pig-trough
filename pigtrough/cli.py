"""pigtrough command line: list | new | build | check | serve | trends | content."""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .builder import build_game, build_to_disk, output_dir
from .genres import GENRES, get_genre
from .paths import PACKAGE_DIR, games_dir, themes_dirs
from .spec import load_spec, resolve_spec_path, slugify
from .themes import available_themes, load_theme
from .tools import rojo_build, rojo_serve
from .validate import check_luau, validate_tree

DEFAULT_OUT = Path("build")


def cmd_list(args) -> int:
    print("Genres:")
    for g in GENRES.values():
        print(f"  {g.name:<12} {g.description}")
    print("Themes:")
    for name in available_themes():
        print(f"  {name:<12} {load_theme(name).display_name}")
    specs = sorted(games_dir().glob("*.json"))
    if specs:
        print("Games:")
        for p in specs:
            print(f"  {p.stem}")
    return 0


def cmd_new(args) -> int:
    genre = get_genre(args.genre)
    load_theme(args.theme)
    slug = slugify(args.slug)
    path = games_dir() / f"{slug}.json"
    if path.exists() and not args.force:
        print(f"{path} already exists (use --force to overwrite)", file=sys.stderr)
        return 1
    spec = {
        "name": args.name or slug.replace("-", " ").title(),
        "genre": genre.name,
        "theme": args.theme,
        "seed": args.seed if args.seed is not None else random.randrange(1, 1_000_000),
        "params": dict(genre.defaults),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, indent=2) + "\n", "utf-8")
    print(f"Created {path}")
    return 0


def cmd_build(args) -> int:
    spec = load_spec(resolve_spec_path(args.spec))
    out, result = build_to_disk(spec, args.out, force=args.force)
    print(f"[pigtrough] {spec.slug} -> {out}: {result.summary()}")
    if args.place:
        rojo_build(out / "default.project.json", Path(args.place))
    return 0


def cmd_check(args) -> int:
    spec = load_spec(resolve_spec_path(args.spec))
    tree = build_game(spec)
    problems = validate_tree(tree)
    luau = check_luau(tree)
    if luau is None:
        print("luau-compile not found; skipping Luau syntax check")
    else:
        problems += luau
    if not problems:
        with tempfile.TemporaryDirectory() as tmp:
            from .filetree import sync

            sync(tree, Path(tmp) / spec.slug)
            try:
                rojo_build(Path(tmp) / spec.slug / "default.project.json", Path(tmp) / "check.rbxlx")
            except RuntimeError as e:
                print(f"{e}; skipping Rojo build check")
            except subprocess.CalledProcessError:
                problems.append("rojo build failed (see output above)")
    for p in problems:
        print(f"  x {p}")
    print(f"{spec.slug}: {len(tree)} files, {'OK' if not problems else f'{len(problems)} problem(s)'}")
    return 1 if problems else 0


def _watch_snapshot(paths: list[Path]) -> dict[Path, float]:
    snap = {}
    for root in paths:
        files = [root] if root.is_file() else root.rglob("*") if root.is_dir() else []
        for f in files:
            if f.is_file() and "__pycache__" not in f.parts:
                snap[f] = f.stat().st_mtime
    return snap


def cmd_serve(args) -> int:
    spec_path = resolve_spec_path(args.spec)
    spec = load_spec(spec_path)
    out = output_dir(spec, args.out)
    # Builds run in a subprocess so edits to generator Python code are picked up too.
    build_cmd = [sys.executable, "-m", "pigtrough", "build", str(spec_path), "--out", str(args.out)]
    if args.force:
        build_cmd.append("--force")

    def rebuild() -> bool:
        return subprocess.run(build_cmd).returncode == 0

    if not rebuild():
        return 1
    rojo = None if args.no_rojo else rojo_serve(out / "default.project.json", args.port)
    watched = [spec_path, PACKAGE_DIR, *themes_dirs(), *spec.include]
    print(f"[pigtrough] watching {len(watched)} locations; edit the spec, themes or generators to regenerate. Ctrl+C to stop.")
    snapshot = _watch_snapshot(watched)
    try:
        while True:
            time.sleep(0.5)
            if rojo and rojo.poll() is not None:
                print("[pigtrough] rojo exited", file=sys.stderr)
                return rojo.returncode or 1
            current = _watch_snapshot(watched)
            if current != snapshot:
                time.sleep(0.3)  # let editors finish writing
                snapshot = _watch_snapshot(watched)
                if not rebuild():
                    print("[pigtrough] build failed; Studio keeps the last good version", file=sys.stderr)
    except KeyboardInterrupt:
        return 0
    finally:
        if rojo and rojo.poll() is None:
            rojo.terminate()


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def cmd_trends(args) -> int:
    from .trends import TrendLog, TwitchSource, YouTubeSource, collect, default_log_path, format_summary, load_env_file
    from .trends.twitch import ENV_ID, ENV_SECRET
    from .trends.youtube import ENV_KEY

    load_env_file()
    factories = {
        "youtube": (lambda: YouTubeSource.from_env(regions=_csv(args.regions), chart_pages=args.youtube_pages,
                                                   searches=_csv(args.youtube_search)), ENV_KEY),
        "twitch": (lambda: TwitchSource.from_env(games=_csv(args.twitch_games), stream_pages=args.twitch_pages),
                   f"{ENV_ID} and {ENV_SECRET}"),
    }
    wanted = _csv(args.sources)
    unknown = [s for s in wanted if s not in factories]
    if unknown:
        raise ValueError(f"Unknown trend source(s) {', '.join(unknown)}; available: {', '.join(factories)}")
    sources, skipped = [], {}
    for name in wanted:
        make, needs = factories[name]
        source = make()
        if source:
            sources.append(source)
        else:
            skipped[name] = f"set {needs}"
            print(f"[trends] skipping {name}: set {needs}", file=sys.stderr)
    if not sources:
        print("error: no trend source has credentials configured", file=sys.stderr)
        return 1
    log = TrendLog(args.log or default_log_path())
    print(f"[trends] logging to {log.path}")
    summary = collect(sources, log, top=args.top, skipped=skipped)
    print(format_summary(summary))
    print(f"[trends] full results: {log.path}")
    found = summary.get("youtube", {}).get("videos", 0) + summary.get("twitch", {}).get("streams", 0)
    if not found:
        print("error: every source came back empty; see the failed calls in the log", file=sys.stderr)
    return 0 if found else 1


def cmd_content(args) -> int:
    from .content import load_sources, save_sources, scrape_topic, write_content_pack

    if args.sources:
        sources = load_sources(args.sources)
        print(f"[content] loaded {len(sources)} sources from {args.sources}")
    else:
        print(f"[content] scraping freely licensed media for {args.topic!r} ...")
        sources = scrape_topic(args.topic, limit=args.limit)
        print(f"[content] found {len(sources)} usable sources")
    if not sources:
        print("error: no freely licensed media found for that topic; try a broader topic", file=sys.stderr)
        return 1
    if args.scrape_only:
        path = save_sources(sources, args.out / f"{args.topic.replace(' ', '-')}-sources.json")
        print(f"[content] sources -> {path}")
        return 0
    out = write_content_pack(args.topic, sources, args.out, seed=args.seed, force=args.force)
    print(f"[content] pack -> {out} (skins/cosmetics/map elements in content.json, theme in theme.json)")
    print("[content] review names, prices and attribution in README.md before publishing")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pigtrough", description="Generate Roblox games and sync them with Rojo.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list genres, themes and game specs").set_defaults(func=cmd_list)

    p = sub.add_parser("new", help="create a game spec in ./games")
    p.add_argument("slug")
    p.add_argument("--genre", required=True)
    p.add_argument("--theme", required=True)
    p.add_argument("--name")
    p.add_argument("--seed", type=int)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_new)

    for name, func, help_text in (
        ("build", cmd_build, "generate the Rojo project for a spec"),
        ("check", cmd_check, "generate in memory and validate (JSON, Luau syntax, rojo build)"),
        ("serve", cmd_serve, "build, run `rojo serve`, and regenerate on changes"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("spec", help="spec path or slug in ./games")
        if name != "check":
            p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output root (default: build)")
            p.add_argument("--force", action="store_true", help="allow writing into a non-pigtrough directory")
        if name == "build":
            p.add_argument("--place", help="also run `rojo build` to this .rbxl/.rbxlx file")
        if name == "serve":
            p.add_argument("--port", type=int)
            p.add_argument("--no-rojo", action="store_true", help="only regenerate; run rojo yourself")
        p.set_defaults(func=func)

    p = sub.add_parser("trends", help="log trending videos, streams, tags and topics from YouTube and Twitch")
    p.add_argument("--sources", default="youtube,twitch", help="comma list (default: youtube,twitch)")
    p.add_argument("--log", type=Path, help="JSONL log file (default: trends/logs/trends-<utc time>.jsonl)")
    p.add_argument("--regions", default="US", help="YouTube region codes, comma list (default: US)")
    p.add_argument("--youtube-pages", type=int, default=1, help="pages of 50 from the Gaming chart per region")
    p.add_argument("--youtube-search", default="roblox",
                   help="comma list of searches for the week's most-viewed videos, 100 quota units each; '' to skip")
    p.add_argument("--twitch-games", default="Roblox", help="Twitch categories to read live streams from")
    p.add_argument("--twitch-pages", type=int, default=3, help="pages of 100 streams per category")
    p.add_argument("--top", type=int, default=15, help="entries per ranked list in the summary")
    p.set_defaults(func=cmd_trends)

    p = sub.add_parser("content", help="scrape media for a topic and generate skins/cosmetics/map elements")
    p.add_argument("topic", help="topic to generate content for, e.g. 'deep sea'")
    p.add_argument("--limit", type=int, default=12, help="max media sources to scrape (default: 12)")
    p.add_argument("--out", type=Path, default=Path("content"), help="output root (default: content)")
    p.add_argument("--seed", type=int, default=0, help="generation seed (default: 0)")
    p.add_argument("--sources", type=Path, help="use a saved sources.json instead of scraping (offline)")
    p.add_argument("--scrape-only", action="store_true", help="only scrape and save sources, don't generate")
    p.add_argument("--force", action="store_true", help="allow writing into a non-pigtrough directory")
    p.set_defaults(func=cmd_content)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, KeyError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
