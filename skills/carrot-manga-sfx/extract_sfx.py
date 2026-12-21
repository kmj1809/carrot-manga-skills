#!/usr/bin/env python3
"""
Local CarrotMangaTranslator SFX candidate extractor & fallback contact-sheet builder.
Reads chapter.json directly from disk (0 MCP calls, 0 tokens):
- Lists chapters with SFX candidate counts (--list)
- Extracts unresolved auto (FX*) + manual (manual-*) SFX regions in original pixel coords,
  filtering out overlaps with existing text blocks (--chapter <id> --out <path>)
- Optionally builds a labeled contact sheet image ONLY for OCR-failed/empty items (--sheet)
"""
import argparse
import json
import math
import os
from pathlib import Path

DEFAULT_WORKS_DIR = Path(
    os.environ.get(
        "CARROT_WORKS_DIR",
        str(Path.home() / r"AppData\Local\Programs\carrot-manga-translator\data\library\works"),
    )
)


def load_json(path: Path):
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def iou(a: dict, b: dict) -> float:
    x1 = max(a["x"], b["x"])
    y1 = max(a["y"], b["y"])
    x2 = min(a["x"] + a["w"], b["x"] + b["w"])
    y2 = min(a["y"] + a["h"], b["y"] + b["h"])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0:
        return 0.0
    area = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / area if area > 0 else 0.0


def find_chapter(chapter_id: str):
    for ch_json in DEFAULT_WORKS_DIR.rglob("chapter.json"):
        if ch_json.parent.name == chapter_id:
            return ch_json.parent
    return None


def cmd_list():
    rows = []
    for ch_json in DEFAULT_WORKS_DIR.rglob("chapter.json"):
        data = load_json(ch_json)
        if not data:
            continue
        pages = data.get("pages") or []
        auto_n = sum(len((pg.get("soundEffectReview") or {}).get("regions") or []) for pg in pages)
        man_n = sum(len((pg.get("soundEffectReview") or {}).get("manualRegions") or []) for pg in pages)
        res_n = sum(len((pg.get("soundEffectReview") or {}).get("resolvedRegions") or []) for pg in pages)
        if auto_n or man_n or res_n:
            rows.append((ch_json.parent.name, data.get("title") or ch_json.parent.name, len(pages), auto_n, man_n, res_n))
    for cid, title, pcnt, auto_n, man_n, res_n in rows:
        print(f"{cid} | {title} | pages={pcnt} | auto={auto_n} manual={man_n} resolved={res_n}")


def extract_candidates(ch_dir: Path):
    data = load_json(ch_dir / "chapter.json")
    pages_out = []
    total = 0
    skipped_overlap = 0
    skipped_resolved = 0

    for idx, pg in enumerate(data.get("pages") or []):
        name = pg.get("fileName") or pg.get("name") or f"page-{idx}"
        sr = pg.get("soundEffectReview") or {}
        resolved_ids = {r.get("regionId") for r in (sr.get("resolvedRegions") or []) if r.get("regionId")}
        excluded_ids = {
            o.get("regionId")
            for o in (sr.get("regionOverrides") or [])
            if o.get("action") == "exclude" or o.get("excluded") is True
        }

        img_w = pg.get("width") or 0
        img_h = pg.get("height") or 0
        if not img_w or not img_h:
            from PIL import Image
            img_path = ch_dir / "originals" / name
            if img_path.exists():
                with Image.open(img_path) as im:
                    img_w, img_h = im.size

        raw_items = []
        for r in sr.get("regions") or []:
            raw_items.append(("auto", r))
        for r in sr.get("manualRegions") or []:
            raw_items.append(("manual", r))

        targets = []
        for kind, r in raw_items:
            rid = r.get("id")
            if rid in resolved_ids:
                skipped_resolved += 1
                continue
            if rid in excluded_ids:
                continue
            bb = r.get("bbox")
            if not bb:
                continue
            # Check overlap with existing blocks
            if any(iou(bb, b.get("bbox", {})) > 0.1 for b in (pg.get("blocks") or []) if b.get("bbox")):
                skipped_overlap += 1
                continue
            rect = {
                "x": round(bb["x"] / 1000.0 * img_w, 1),
                "y": round(bb["y"] / 1000.0 * img_h, 1),
                "w": round(bb["w"] / 1000.0 * img_w, 1),
                "h": round(bb["h"] / 1000.0 * img_h, 1),
            }
            targets.append({
                "regionId": rid,
                "sourceKind": kind,
                "sourceRect": rect,
            })
            total += 1

        if targets:
            pages_out.append({
                "pageIndex": idx,
                "fileName": name,
                "pageId": pg["id"],
                "width": img_w,
                "height": img_h,
                "targets": targets,
            })

    return {
        "chapterId": ch_dir.name,
        "title": data.get("title") or ch_dir.name,
        "totalCandidates": total,
        "skippedOverlap": skipped_overlap,
        "skippedResolved": skipped_resolved,
        "pages": pages_out,
    }


def make_sheet(ch_dir: Path, extracted: dict, out_path: Path, filter_keys: set[str] | None = None):
    from PIL import Image, ImageDraw

    crops = []
    for pg in extracted["pages"]:
        name = pg["fileName"]
        img_path = ch_dir / "originals" / name
        if not img_path.exists():
            continue
        im = Image.open(img_path).convert("RGB")
        W, H = im.size
        for t in pg["targets"]:
            key = f"{name}:{t['regionId']}"
            if filter_keys and key not in filter_keys and t["regionId"] not in filter_keys:
                continue
            rc = t["sourceRect"]
            pad = 28
            x1 = max(0, int(rc["x"] - pad))
            y1 = max(0, int(rc["y"] - pad))
            x2 = min(W, int(rc["x"] + rc["w"] + pad))
            y2 = min(H, int(rc["y"] + rc["h"] + pad))
            c = im.crop((x1, y1, x2, y2))
            c.thumbnail((300, 268))
            crops.append((f"{name} {t['regionId']}", c))

    if not crops:
        print("No crops matched for sheet.")
        return

    cols = min(4, len(crops))
    rows = math.ceil(len(crops) / cols)
    cell_w, cell_h = 320, 320
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (245, 245, 245))
    draw = ImageDraw.Draw(sheet)
    for idx, (label, c) in enumerate(crops):
        r, col = divmod(idx, cols)
        ox, oy = col * cell_w, r * cell_h
        draw.rectangle([ox + 2, oy + 2, ox + cell_w - 3, oy + cell_h - 3], outline=(180, 180, 180), width=2)
        draw.text((ox + 10, oy + 8), label, fill=(200, 0, 0))
        px = ox + (cell_w - c.width) // 2
        py = oy + 32 + (cell_h - 36 - c.height) // 2
        sheet.paste(c, (px, py))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    print(f"Saved sheet: {out_path} ({sheet.size[0]}x{sheet.size[1]}, count={len(crops)})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--chapter", type=str)
    ap.add_argument("--out", type=str)
    ap.add_argument("--sheet", type=str)
    ap.add_argument("--only", type=str, help="Comma-separated page:regionId or regionId filter for --sheet")
    args = ap.parse_args()

    if args.list:
        cmd_list()
        return

    if not args.chapter:
        ap.error("--chapter is required unless --list is set")

    ch_dir = find_chapter(args.chapter)
    if not ch_dir:
        raise SystemExit(f"Chapter not found: {args.chapter}")

    extracted = extract_candidates(ch_dir)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(extracted, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"Extracted {extracted['totalCandidates']} candidates across {len(extracted['pages'])} pages "
            f"(skippedOverlap={extracted['skippedOverlap']}, skippedResolved={extracted['skippedResolved']}) -> {out_p}"
        )
    else:
        print(json.dumps(extracted, ensure_ascii=False, indent=2))

    if args.sheet:
        filt = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
        make_sheet(ch_dir, extracted, Path(args.sheet), filt)


if __name__ == "__main__":
    main()
