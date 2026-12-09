#!/usr/bin/env python3
"""List / replace Texture2D assets inside an extracted APK's `assets/` tree.

The login/menu art (logo + banner) lives in the built-in scene bundles under
`assets/bin/Data` and `assets/Bundle`. This tool finds textures by name and
swaps them for a PNG/WebP (resized to the original dimensions so the UI layout
is unchanged).

Workflow (no-root, release):
    unzip game.apk -d game
    python3 tools/patch/patch_texture.py --assets game/assets --list \
        --filter logo,banner,bottom,login,title,menu
    python3 tools/patch/patch_texture.py --assets game/assets \
        --set BottomPic="ATG Private_ A Neon Christmas Heist.webp" \
        --set <LogoTextureName>="ATG Private_ Gritty Christmas Crew Logo.webp"
    cd game && zip -r ../game-patched.apk . && cd ..
    zipalign -f -p 4 game-patched.apk game-aligned.apk
    apksigner sign --ks my.keystore --out game-release.apk game-aligned.apk
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

import UnityPy
from PIL import Image


def iter_asset_files(assets_dir: str):
    for pat in ("bin/Data/*", "Bundle/**/*.bundle"):
        for f in glob.glob(os.path.join(assets_dir, pat), recursive=True):
            if os.path.isfile(f):
                yield f


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assets", required=True,
                    help="extracted APK 'assets' dir (contains bin/ and Bundle/)")
    ap.add_argument("--list", action="store_true", help="list Texture2D names")
    ap.add_argument("--filter", default="",
                    help="comma-separated name substrings to show when listing")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=IMAGE",
                    help="replace Texture2D NAME with IMAGE (resized); repeatable")
    a = ap.parse_args()

    filters = [x.strip().lower() for x in a.filter.split(",") if x.strip()]
    mapping = {}
    for pair in a.set:
        if "=" not in pair:
            sys.exit("bad --set %r (expected NAME=IMAGE)" % pair)
        name, img = pair.split("=", 1)
        mapping[name] = img

    if a.list or not mapping:
        for f in iter_asset_files(a.assets):
            try:
                env = UnityPy.load(f)
            except Exception:
                continue
            for obj in env.objects:
                if obj.type.name != "Texture2D":
                    continue
                try:
                    d = obj.read()
                    n, w, h = d.m_Name, d.m_Width, d.m_Height
                except Exception:
                    continue
                if filters and not any(k in n.lower() for k in filters):
                    continue
                print("%-34s %4dx%-4d  %s" % (n, w, h, os.path.relpath(f, a.assets)))
        return

    done = set()
    for f in iter_asset_files(a.assets):
        try:
            env = UnityPy.load(f)
        except Exception:
            continue
        changed = False
        for obj in env.objects:
            if obj.type.name != "Texture2D":
                continue
            try:
                d = obj.read()
                n = d.m_Name
            except Exception:
                continue
            if n in mapping and n not in done:
                img = Image.open(mapping[n]).convert("RGBA")
                img = img.resize((d.m_Width, d.m_Height))
                d.image = img
                try:
                    d.save()
                except Exception:
                    obj.save()
                changed = True
                done.add(n)
                print("replaced %r (%dx%d) in %s" %
                      (n, d.m_Width, d.m_Height, os.path.relpath(f, a.assets)))
        if changed:
            try:
                env.save()
            except Exception as e:
                print("WARN: save failed for %s: %s" % (f, e))

    missing = set(mapping) - done
    if missing:
        print("NOT FOUND:", sorted(missing))


if __name__ == "__main__":
    main()
