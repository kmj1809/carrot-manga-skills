#!/usr/bin/env python3
"""
Local CarrotMangaTranslator SFX candidate extractor & fallback contact-sheet builder.
Reads chapter.json directly from disk (0 MCP calls, 0 tokens):
- Lists chapters with SFX candidate counts (--list)
- Mirrors Carrot's resolvePendingSoundEffectReviewRegions logic:
  * skips resolvedRegions & dismissedRegionIds
  * applies regionOverrides user-edited bboxes
  * preserves user-reviewed (manualRegions / regionOverrides) even when overlapping blocks,
    flagging allowOverlap=true when materialize needs it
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
        str(Path.home() / "AppData" / "Local" / "Programs" / "carrot-manga-translator" / "data" / "library" / "works"),
    )
)

# Mirrors src/shared/soundEffectReview.ts in CarrotMangaTranslator
REGION_OVERLAP_HIDE_RATIO = 0.16
BLOCK_OVERLAP_HIDE_RATIO = 0.40


def load_json(path: Path):
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def intersection_area(a: dict, b: dict) -> float:
    x1 = max(float(a["x"]), float(b["x"]))
    y1 = max(float(a["y"]), float(b["y"]))
    x2 = min(float(a["x"]) + float(a["w"]), float(b["x"]) + float(b["w"]))
    y2 = min(float(a["y"]) + float(a["h"]), float(b["y"]) + float(b["h"]))
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def region_conflicts_with_block(region_bb: dict, block_bb: dict) -> bool:
    inter = intersection_area(region_bb, block_bb)
    if inter <= 0.0:
        return False
    r_area = max(1.0, float(region_bb["w"]) * float(region_bb["h"]))
    b_area = max(1.0, float(block_bb["w"]) * float(block_bb["h"]))
    return (inter / r_area >= REGION_OVERLAP_HIDE_RATIO) or (inter / b_area >= BLOCK_OVERLAP_HIDE_RATIO)


def find_chapter(works_dir: Path, chapter_id: str):
    for ch_json in works_dir.rglob("chapter.json"):
        if ch_json.parent.name == chapter_id:
            return ch_json.parent
    return None


def cmd_list(works_dir: Path):
    rows = []
    for ch_json in works_dir.rglob("chapter.json"):
        data = load_json(ch_json)
        if not data:
            continue
        pages = data.get("pages") or []
        auto_n = sum(len((pg.get("soundEffectReview") or {}).get("regions") or []) for pg in pages)
        man_n = sum(len((pg.get("soundEffectReview") or {}).get("manualRegions") or []) for pg in pages)
        res_n = sum(len((pg.get("soundEffectReview") or {}).get("resolvedRegions") or []) for pg in pages)
        dis_n = sum(len((pg.get("soundEffectReview") or {}).get("dismissedRegionIds") or []) for pg in pages)
        if auto_n or man_n or res_n:
            rows.append((ch_json.parent.name, data.get("title") or ch_json.parent.name, len(pages), auto_n, man_n, res_n, dis_n))
    for cid, title, pcnt, auto_n, man_n, res_n, dis_n in rows:
        print(f"{cid} | {title} | pages={pcnt} | auto={auto_n} manual={man_n} resolved={res_n} dismissed={dis_n}")


def extract_candidates(ch_dir: Path):
    data = load_json(ch_dir / "chapter.json")
    pages_out = []
    total = 0
    skipped_overlap = 0
    skipped_resolved = 0
    skipped_dismissed = 0

    for idx, pg in enumerate(data.get("pages") or []):
        name = pg.get("fileName") or pg.get("name") or f"page-{idx}"
        sr = pg.get("soundEffectReview") or {}
        resolved_ids = {r.get("regionId") for r in (sr.get("resolvedRegions") or []) if r.get("regionId")}
        dismissed_ids = set(sr.get("dismissedRegionIds") or [])
        overrides = {
            o.get("regionId"): o.get("bbox")
            for o in (sr.get("regionOverrides") or [])
            if o.get("regionId") and o.get("bbox")
        }
        manual_regions = sr.get("manualRegions") or []
        user_reviewed = set(overrides.keys()) | {r.get("id") for r in manual_regions if r.get("id")}

        img_w = pg.get("width") or 0
        img_h = pg.get("height") or 0
        if not img_w or not img_h:
            from PIL import Image
            img_path = ch_dir / "originals" / name
            if img_path.exists():
                with Image.open(img_path) as im:
                    img_w, img_h = im.size

        blocks = [b for b in (pg.get("blocks") or []) if b.get("bbox")]
        non_sound_blocks = [b for b in blocks if b.get("textRole") != "sound"]

        raw_items = []
        for r in sr.get("regions") or []:
            rid = r.get("id")
            bb = overrides.get(rid) or r.get("bbox")
            raw_items.append(("auto", rid, bb))
        for r in manual_regions:
            raw_items.append(("manual", r.get("id"), r.get("bbox")))

        targets = []
        for kind, rid, bb in raw_items:
            if not rid or not bb:
                continue
            if rid in resolved_ids:
                skipped_resolved += 1
                continue
            if rid in dismissed_ids:
                skipped_dismissed += 1
                continue

            # Auto regions (not user-reviewed) that conflict with non-sound blocks are hidden by Carrot
            if rid not in user_reviewed and any(region_conflicts_with_block(bb, b["bbox"]) for b in non_sound_blocks):
                skipped_overlap += 1
                continue

            # materializeSoundEffects requires allowOverlap=true if conflicting with ANY existing block
            needs_allow_overlap = any(region_conflicts_with_block(bb, b["bbox"]) for b in blocks)

            rect = {
                "x": round(float(bb["x"]) / 1000.0 * img_w, 1),
                "y": round(float(bb["y"]) / 1000.0 * img_h, 1),
                "w": round(float(bb["w"]) / 1000.0 * img_w, 1),
                "h": round(float(bb["h"]) / 1000.0 * img_h, 1),
            }
            targets.append({
                "regionId": rid,
                "sourceKind": kind,
                "allowOverlap": needs_allow_overlap,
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
        "skippedDismissed": skipped_dismissed,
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
    ap = argparse.ArgumentParser(description="Extract CarrotMangaTranslator SFX candidates locally.")
    ap.add_argument("--works-dir", type=Path, default=DEFAULT_WORKS_DIR)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--chapter", type=str)
    ap.add_argument("--out", type=str)
    ap.add_argument("--sheet", type=str)
    ap.add_argument("--only", type=str, help="Comma-separated page:regionId or regionId filter for --sheet")
    args = ap.parse_args()

    if args.list:
        cmd_list(args.works_dir)
        return

    if not args.chapter:
        ap.error("--chapter is required unless --list is set")

    ch_dir = find_chapter(args.works_dir, args.chapter)
    if not ch_dir:
        raise SystemExit(f"Chapter not found: {args.chapter}")

    extracted = extract_candidates(ch_dir)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(extracted, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"Extracted {extracted['totalCandidates']} candidates across {len(extracted['pages'])} pages "
            f"(skippedOverlap={extracted['skippedOverlap']}, skippedResolved={extracted['skippedResolved']}, "
            f"skippedDismissed={extracted['skippedDismissed']}) -> {out_p}"
        )
    else:
        print(json.dumps(extracted, ensure_ascii=False, indent=2))

    if args.sheet:
        filt = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
        make_sheet(ch_dir, extracted, Path(args.sheet), filt)


if __name__ == "__main__":
    main()
