#!/usr/bin/env python3
"""
Local CarrotMangaTranslator library extractor.
Reads work.json, style-guide.json, and chapter.json directly from disk (0 MCP calls, 0 tokens)
and outputs a compact text summary with pre-computed pixel crop rects for Helium workers.
"""
import argparse
import json
import os
import sys
from pathlib import Path

DEFAULT_WORKS_DIR = Path(
    os.environ.get(
        "CARROT_WORKS_DIR",
        str(Path.home() / "AppData" / "Local" / "Programs" / "carrot-manga-translator" / "data" / "library" / "works"),
    )
)


def load_json(path: Path):
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def calc_crop_rect(bbox: dict, img_w: int, img_h: int) -> tuple[int, int, int, int]:
    if not bbox or not img_w or not img_h:
        return (0, 0, min(img_w or 0, 200), min(img_h or 0, 200))
    bx = float(bbox.get("x", 0)) / 1000.0 * img_w
    by = float(bbox.get("y", 0)) / 1000.0 * img_h
    bw = float(bbox.get("w", 0)) / 1000.0 * img_w
    bh = float(bbox.get("h", 0)) / 1000.0 * img_h
    pad_x = max(24.0, bw * 0.15)
    pad_y = max(24.0, bh * 0.15)
    x1 = max(0, int(round(bx - pad_x)))
    y1 = max(0, int(round(by - pad_y)))
    x2 = min(img_w, int(round(bx + bw + pad_x)))
    y2 = min(img_h, int(round(by + bh + pad_y)))
    return (x1, y1, max(1, x2 - x1), max(1, y2 - y1))


def one_line(text: str | None) -> str:
    if not text:
        return "(empty)"
    return text.replace("\r\n", "\n").replace("\n", "\\n").strip()


def cmd_list(works_dir: Path):
    if not works_dir.exists():
        print(f"ERROR: works directory not found: {works_dir}", file=sys.stderr)
        sys.exit(1)
    for work_dir in sorted(works_dir.iterdir()):
        if not work_dir.is_dir():
            continue
        work = load_json(work_dir / "work.json")
        if not work:
            continue
        print(f"WORK | {work.get('id')} | {work.get('title')}")
        chap_order = work.get("chapterOrder") or []
        chap_dirs = {p.name: p for p in (work_dir / "chapters").iterdir() if p.is_dir()} if (work_dir / "chapters").exists() else {}
        ordered_ids = [cid for cid in chap_order if cid in chap_dirs] + [cid for cid in sorted(chap_dirs) if cid not in chap_order]
        for idx, cid in enumerate(ordered_ids, 1):
            cj = load_json(chap_dirs[cid] / "chapter.json")
            if not cj:
                continue
            pages = cj.get("pages") or []
            total_blocks = sum(len(p.get("blocks") or []) for p in pages)
            empty_src = sum(1 for p in pages for b in (p.get("blocks") or []) if not (b.get("sourceText") or "").strip())
            empty_tr = sum(1 for p in pages for b in (p.get("blocks") or []) if not (b.get("translatedText") or "").strip())
            print(
                f"  CH{idx} | {cid} | {cj.get('title')} | pages={len(pages)} blocks={total_blocks} emptySrc={empty_src} emptyTr={empty_tr}"
            )


def find_chapter(works_dir: Path, chapter_id: str):
    for work_dir in works_dir.iterdir():
        if not work_dir.is_dir():
            continue
        chap_file = work_dir / "chapters" / chapter_id / "chapter.json"
        if chap_file.exists():
            return work_dir, chap_file
    return None, None


def cmd_extract(works_dir: Path, chapter_id: str, out_path: str | None):
    work_dir, chap_file = find_chapter(works_dir, chapter_id)
    if not chap_file:
        print(f"ERROR: chapterId not found: {chapter_id}", file=sys.stderr)
        sys.exit(1)

    work = load_json(work_dir / "work.json") or {}
    sg = load_json(work_dir / "style-guide.json") or {}
    cj = load_json(chap_file) or {}

    lines: list[str] = []
    lines.append(f"# Work: {work.get('title', '')}")
    lines.append(f"- workId: `{work.get('id', work_dir.name)}`")
    lines.append(f"- chapterId: `{chapter_id}`")
    lines.append(f"- chapterTitle: {cj.get('title', '')}")

    # List sibling chapters for series naming context
    chap_order = work.get("chapterOrder") or []
    chap_root = work_dir / "chapters"
    if chap_root.exists():
        cids = [c for c in chap_order if (chap_root / c / "chapter.json").exists()]
        for p in sorted(chap_root.iterdir()):
            if p.is_dir() and p.name not in cids and (p / "chapter.json").exists():
                cids.append(p.name)
        lines.append(f"- totalChaptersInWork: {len(cids)}")
        for i, cid in enumerate(cids, 1):
            c_meta = load_json(chap_root / cid / "chapter.json") or {}
            marker = " (TARGET)" if cid == chapter_id else ""
            lines.append(f"  - CH{i}: `{cid}` | {c_meta.get('title', '')}{marker}")

    # Compact work context (style-guide.json)
    overview = (sg.get("overview") or "").strip()
    if overview:
        lines.append("\n## Work Overview")
        lines.append(overview)

    chars = [c for c in (sg.get("characters") or []) if c.get("enabled", True)]
    if chars:
        lines.append("\n## Characters")
        for c in chars:
            name = c.get("name") or c.get("target") or ""
            aliases = ", ".join(c.get("aliases") or [])
            style = c.get("customSpeechStyle") or c.get("speechStyle") or ""
            note = c.get("note") or ""
            parts = [f"**{name}**"]
            if aliases:
                parts.append(f"aliases=[{aliases}]")
            if style:
                parts.append(f"style={one_line(style)}")
            if note:
                parts.append(f"note={one_line(note)}")
            lines.append("- " + " | ".join(parts))

    glossary = [g for g in (sg.get("glossary") or []) if g.get("enabled", True)]
    if glossary:
        lines.append("\n## Glossary")
        for g in glossary:
            src = g.get("source") or ""
            tgt = g.get("target") or ""
            cat = g.get("category") or ""
            note = g.get("note") or ""
            suffix = f" ({cat})" if cat else ""
            if note:
                suffix += f" — {one_line(note)}"
            lines.append(f"- {src} → {tgt}{suffix}")

    pages = cj.get("pages") or []
    zero_block_pages = []
    empty_src_pages = []
    lines.append(f"\n## Pages ({len(pages)} total) — format: blockId | x,y,w,h | src [=> tr]")

    for p in pages:
        pname = p.get("name") or ""
        pid = p.get("id") or ""
        pw = int(p.get("width") or 0)
        ph = int(p.get("height") or 0)
        blocks = p.get("blocks") or []
        if not blocks:
            zero_block_pages.append(f"{pname} ({pid})")
            continue
        order = p.get("blockOrder") or []
        by_id = {b.get("id"): b for b in blocks}
        ordered_blocks = [by_id[bid] for bid in order if bid in by_id]
        seen = {b.get("id") for b in ordered_blocks}
        ordered_blocks.extend(b for b in blocks if b.get("id") not in seen)

        if any(not (b.get("sourceText") or "").strip() for b in ordered_blocks):
            empty_src_pages.append(f"{pname} ({pid})")

        lines.append(f"\n### {pname} | {pid} | {pw}x{ph}")
        for b in ordered_blocks:
            bid = b.get("id") or ""
            rx, ry, rw, rh = calc_crop_rect(b.get("bbox"), pw, ph)
            src = one_line(b.get("sourceText"))
            tr_raw = (b.get("translatedText") or "").strip()
            if tr_raw:
                lines.append(f"{bid} | {rx},{ry},{rw},{rh} | {src} => {one_line(tr_raw)}")
            else:
                lines.append(f"{bid} | {rx},{ry},{rw},{rh} | {src}")

    if zero_block_pages:
        lines.append("\n## Zero-Block Pages (skipped)")
        lines.append(", ".join(zero_block_pages))
    if empty_src_pages:
        lines.append("\n## Pages With Empty SourceText (OCR needed?)")
        lines.append(", ".join(empty_src_pages))

    output = "\n".join(lines) + "\n"
    if out_path:
        out_file = Path(out_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(output, encoding="utf-8")
        print(f"WROTE {out_file} ({len(output)} chars, {len(pages)} pages)")
    else:
        sys.stdout.write(output)


def main():
    parser = argparse.ArgumentParser(description="Extract CarrotMangaTranslator chapter data locally.")
    parser.add_argument("--works-dir", type=Path, default=DEFAULT_WORKS_DIR)
    parser.add_argument("--list", action="store_true", help="List all works and chapters")
    parser.add_argument("--chapter", type=str, help="Chapter UUID to extract")
    parser.add_argument("--out", type=str, help="Output file path (defaults to stdout)")
    args = parser.parse_args()

    if args.list:
        cmd_list(args.works_dir)
    elif args.chapter:
        cmd_extract(args.works_dir, args.chapter, args.out)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
