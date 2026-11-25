"""Download the handwriting fonts and the GnuMICR E-13B font into data/fonts/.

Usage:  python -m synth.download_fonts [--fonts-dir data/fonts]

Fonts that fail to download are skipped with a warning (the generator also
skips missing fonts). Licences: Google Fonts families are SIL OFL 1.1 except
Homemade Apple (Apache 2.0). GnuMICR is GPL-2 — it is used only to *render*
images and is never committed (data/ is gitignored).
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import requests

LOGGER = logging.getLogger("synth.download_fonts")

GITHUB_API = "https://api.github.com/repos/google/fonts/contents/{path}"

# family -> candidate directories in github.com/google/fonts
HANDWRITING_FONTS: dict[str, list[str]] = {
    "Caveat": ["ofl/caveat"],
    "Homemade Apple": ["apache/homemadeapple", "ofl/homemadeapple"],
    "Dancing Script": ["ofl/dancingscript"],
    "Indie Flower": ["ofl/indieflower"],
    "Reenie Beanie": ["ofl/reeniebeanie"],
    "Shadows Into Light": ["ofl/shadowsintolight"],
    "Kalam": ["ofl/kalam"],
    "Nothing You Could Do": ["ofl/nothingyoucoulddo"],
    "La Belle Aurore": ["ofl/labelleaurore"],
    "Cedarville Cursive": ["ofl/cedarvillecursive"],
}

MICR_URLS: list[str] = [
    "https://raw.githubusercontent.com/alerque/gnumicr/master/GnuMICR.otf",
    "https://raw.githubusercontent.com/alerque/gnumicr/master/GnuMICR.ttf",
]


def family_slug(family: str) -> str:
    return family.replace(" ", "")


def _pick_ttf(entries: list[dict]) -> dict | None:
    ttfs = [e for e in entries if e.get("name", "").lower().endswith(".ttf")]
    if not ttfs:
        return None
    for pref in ("-Regular.ttf", "[wght].ttf", ".ttf"):
        for e in ttfs:
            if e["name"].endswith(pref) and "Italic" not in e["name"]:
                return e
    return ttfs[0]


def download_handwriting(fonts_dir: Path, session: requests.Session) -> dict[str, str]:
    out_dir = fonts_dir / "handwriting"
    out_dir.mkdir(parents=True, exist_ok=True)
    got: dict[str, str] = {}
    for family, dirs in HANDWRITING_FONTS.items():
        dest = out_dir / f"{family_slug(family)}.ttf"
        if dest.is_file() and dest.stat().st_size > 1000:
            got[family] = str(dest)
            continue
        for d in dirs:
            try:
                resp = session.get(GITHUB_API.format(path=d), timeout=30)
                if resp.status_code != 200:
                    continue
                entry = _pick_ttf(resp.json())
                if entry is None:
                    continue
                data = session.get(entry["download_url"], timeout=60)
                data.raise_for_status()
                dest.write_bytes(data.content)
                got[family] = str(dest)
                LOGGER.info("downloaded %s <- %s", family, entry["download_url"])
                break
            except (requests.RequestException, ValueError) as exc:
                LOGGER.warning("failed %s from %s: %s", family, d, exc)
        if family not in got:
            LOGGER.warning("SKIPPED font %s (not available)", family)
    return got


def download_micr(fonts_dir: Path, session: requests.Session) -> str | None:
    out_dir = fonts_dir / "micr"
    out_dir.mkdir(parents=True, exist_ok=True)
    for url in MICR_URLS:
        dest = out_dir / url.rsplit("/", 1)[-1]
        if dest.is_file() and dest.stat().st_size > 1000:
            return str(dest)
        try:
            resp = session.get(url, timeout=60)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
            LOGGER.info("downloaded MICR font <- %s", url)
            return str(dest)
        except requests.RequestException as exc:
            LOGGER.warning("MICR font download failed (%s): %s", url, exc)
    return None


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fonts-dir", default="data/fonts")
    args = parser.parse_args(argv)
    fonts_dir = Path(args.fonts_dir)
    with requests.Session() as session:
        session.headers["User-Agent"] = "chequecheck-v2-font-downloader"
        got = download_handwriting(fonts_dir, session)
        micr = download_micr(fonts_dir, session)
    print(f"handwriting fonts: {len(got)}/{len(HANDWRITING_FONTS)} -> {sorted(got)}")
    print(f"MICR font: {micr or 'MISSING (generator will use the flagged fallback)'}")


if __name__ == "__main__":
    main()
