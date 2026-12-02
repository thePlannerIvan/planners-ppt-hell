import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from canvas_frame import Canvas
from lib.planners_modules import module_script, resolve_module
from prepare_source_material import IMAGE_RE, prepare_source_material

INTERNAL_ROOT = "_internal"

CANONICAL_DIRS = [
    f"{INTERNAL_ROOT}/00_project",
    f"{INTERNAL_ROOT}/00_project/source/assets",
    f"{INTERNAL_ROOT}/01_content",
    f"{INTERNAL_ROOT}/02_svg_source",
    f"{INTERNAL_ROOT}/03_png_preview",
    f"{INTERNAL_ROOT}/04_validation",
    f"{INTERNAL_ROOT}/05_review/versions",
    f"{INTERNAL_ROOT}/06_ppt_output",
    f"{INTERNAL_ROOT}/06_workbench",
    f"{INTERNAL_ROOT}/07_candidates",
    f"{INTERNAL_ROOT}/ref",
]

STARTER_FILES = {
    f"{INTERNAL_ROOT}/01_content/page_content.json": json.dumps(
        {"project": "", "source_path": "", "pages": []}, ensure_ascii=False, indent=2
    ),
    f"{INTERNAL_ROOT}/00_project/page_manifest.json": json.dumps(
        {
            "project": "", "version": "5.0", "route": "slides",
            "template_intake": {"mode": "autonomous"},
            "pages": [],
        },
        ensure_ascii=False, indent=2,
    ),
    f"{INTERNAL_ROOT}/00_project/flow_events.jsonl": "",
}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


_DOC_ANCHOR_RE = re.compile(r"<!--\s*(?:b:[A-Za-z0-9_.-]+|p:[A-Za-z0-9_.:/-]+)\s*-->")
_LEGACY_HASH_ANCHOR_RE = re.compile(r"<!--\s*(?:b:[0-9a-f]{6,12}|p:[A-Za-z0-9_.:/-]+)\s*-->")
_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")


def _match_fence_open(line):
    m = _FENCE_OPEN_RE.match(line)
    if not m:
        return None
    marker, info = m.group(1), m.group(2)
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker)


def _is_fence_close(line, open_fence):
    m = _FENCE_CLOSE_RE.match(line)
    if not m:
        return False
    marker = m.group(1)
    return marker[0] == open_fence[0] and len(marker) >= open_fence[1]


def _find_inline_code_ranges(line):
    ranges = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] != "`":
            i += 1
            continue
        open_len = 0
        while i + open_len < n and line[i + open_len] == "`":
            open_len += 1
        j = i + open_len
        close_start = -1
        while j < n:
            if line[j] != "`":
                j += 1
                continue
            run_len = 0
            while j + run_len < n and line[j + run_len] == "`":
                run_len += 1
            if run_len == open_len:
                close_start = j
                break
            j += run_len
        if close_start != -1:
            ranges.append((i, close_start + open_len))
            i = close_start + open_len
        else:
            i += open_len
    return ranges


def _strip_line_legacy_anchors(line, anchor_re=_LEGACY_HASH_ANCHOR_RE):
    ranges = _find_inline_code_ranges(line)
    matches = [
        (m.start(), m.end())
        for m in anchor_re.finditer(line)
        if not any(m.start() < r_end and m.end() > r_start for r_start, r_end in ranges)
    ]
    if not matches:
        return line, False

    remainder = []
    cursor = 0
    for start, end in matches:
        remainder.append(line[cursor:start])
        cursor = end
    remainder.append(line[cursor:])
    if re.fullmatch(r"[ \t]*", "".join(remainder)):
        return "", True

    cur = line
    for start, end in reversed(matches):
        before = cur[:start]
        after = cur[end:]
        if re.fullmatch(r"[ \t]*", after):
            cur = before.rstrip(" \t")
        elif re.fullmatch(r"[ \t]*", before):
            cur = before + after.lstrip(" \t")
        elif before.endswith((" ", "\t")) and after.startswith((" ", "\t")):
            cur = before + after.lstrip(" \t")
        else:
            cur = before + after
    return cur, False


def _strip_lines_legacy_anchors(lines, anchor_re=_LEGACY_HASH_ANCHOR_RE):
    out = []
    open_fence = None
    for line in lines:
        if open_fence:
            out.append(line)
            if _is_fence_close(line, open_fence):
                open_fence = None
            continue
        fence = _match_fence_open(line)
        if fence:
            open_fence = fence
            out.append(line)
            continue
        stripped, only_anchors = _strip_line_legacy_anchors(line, anchor_re)
        if only_anchors:
            continue
        out.append(stripped)
    return out


def _clean_markdown_for_hash(raw_text):
    """Strip legacy `<!-- b:... -->` / `<!-- p:... -->` anchors outside frontmatter, fences, and inline code."""
    source = raw_text or ""
    bom = "\uFEFF" if source.startswith("\uFEFF") else ""
    text = source[len(bom):]
    eol = "\r\n" if "\r\n" in text else "\n"
    had_trailing_nl = text.endswith("\n") or text.endswith("\r")
    lines = re.split(r"\r?\n", text)
    if had_trailing_nl and lines and lines[-1] == "":
        lines.pop()

    out = []
    idx = 0
    if lines and lines[0].strip() == "---":
        front_end = -1
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                front_end = j
                break
        if front_end != -1:
            out.extend(lines[:front_end + 1])
            idx = front_end + 1

    out.extend(_strip_lines_legacy_anchors(lines[idx:], _LEGACY_HASH_ANCHOR_RE))
    body = eol.join(out)
    suffix = eol if (had_trailing_nl and out) else ""
    return f"{bom}{body}{suffix}"


def _hash_artifact_bytes(source_path, raw_bytes):
    if source_path.suffix.lower() in (".md", ".markdown"):
        cleaned = _clean_markdown_for_hash(raw_bytes.decode("utf-8"))
        return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    return hashlib.sha256(raw_bytes).hexdigest()


def _parse_frontmatter(raw_text):
    """Return (meta_dict, body_text) if text begins with valid YAML-like `---` frontmatter."""
    text = raw_text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return None, text
    meta = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip("\"'")
    return meta, text[end + 5:]


def _tag_fenced_lines(lines):
    """Yield (line, in_fence) pairs, marking fence markers and interior lines as in_fence=True."""
    tagged = []
    open_fence = None
    for line in lines:
        if open_fence:
            tagged.append((line, True))
            if _is_fence_close(line, open_fence):
                open_fence = None
            continue
        fence = _match_fence_open(line)
        if fence:
            open_fence = fence
            tagged.append((line, True))
            continue
        tagged.append((line, False))
    return tagged


def _split_trailing_sources(tagged_lines):
    """Separate trailing contiguous `>` citation blockquotes (outside code fences) from section body."""
    end = len(tagged_lines)
    while end > 0 and not tagged_lines[end - 1][0].strip():
        end -= 1
    first_quote = end
    idx = end - 1
    saw_quote = False
    while idx >= 0:
        line, in_fence = tagged_lines[idx]
        if not in_fence and line.lstrip().startswith(">"):
            saw_quote = True
            first_quote = idx
            idx -= 1
        elif not line.strip() and saw_quote and not in_fence:
            idx -= 1
        else:
            break
    if not saw_quote:
        return tagged_lines, ""
    sources = "\n".join(line.strip() for line, _ in tagged_lines[first_quote:end] if line.strip())
    return tagged_lines[:first_quote], sources


def _collect_page_assets(raw_segments, asset_by_name):
    """Find registered asset IDs referenced by Markdown image syntax (outside code fences) in page segments."""
    found = []
    for seg in raw_segments:
        non_fenced = "\n".join(line for line, in_fence in _tag_fenced_lines(seg.splitlines()) if not in_fence)
        for match in IMAGE_RE.finditer(non_fenced):
            raw_ref = match.group(2).strip()
            ref = raw_ref[1:-1] if raw_ref.startswith("<") and raw_ref.endswith(">") else raw_ref
            if re.match(r"^(?:https?:)?//", ref):
                continue
            aid = asset_by_name.get(Path(ref).name)
            if aid and aid not in found:
                found.append(aid)
    return found


_ATX_HEADING_RE = re.compile(r"^(#{1,3})[ \t]+(.*)$")


def parse_bypage_doc(normalized_text, source_manifest, normalized_source_path, warnings=None):
    """Parse normalized `planners-doc/2` (`doc: by-page`) Markdown into `page_content.json`, or None."""
    meta, body = _parse_frontmatter(normalized_text)
    if not meta or meta.get("contract") != "planners-doc/2" or meta.get("doc") != "by-page":
        return None

    def warn(msg):
        if warnings is not None:
            warnings.append(msg)

    clean_lines = _strip_lines_legacy_anchors(re.split(r"\r?\n", body), _DOC_ANCHOR_RE)
    asset_by_name = {
        Path(a["normalized_path"]).name: a["asset_id"]
        for a in source_manifest.get("assets", [])
        if not a.get("external") and a.get("normalized_path")
    }

    chapters = []
    raw_pages = []
    current_chapter = ""
    current_page = None
    stray_outside = []

    def flush_stray_outside():
        if stray_outside:
            preview = " / ".join(stray_outside)[:120]
            warn(
                f"WARNING [bypage_stray_outside_page] chapter {current_chapter or '(none)'}: "
                f"content outside `##` page ignored: {preview}"
            )
            stray_outside.clear()

    for line, in_fence in _tag_fenced_lines(clean_lines):
        heading = None if in_fence else _ATX_HEADING_RE.match(line)
        if heading and len(heading.group(1)) == 1:
            flush_stray_outside()
            current_chapter = heading.group(2).strip()
            chapters.append(current_chapter)
        elif heading and len(heading.group(1)) == 2:
            flush_stray_outside()
            if current_page is not None:
                raw_pages.append(current_page)
            current_page = {"chapter": current_chapter, "title": heading.group(2).strip(), "lines": []}
        elif current_page is not None:
            current_page["lines"].append((line, in_fence))
        elif line.strip():
            stray_outside.append(line.strip())
    flush_stray_outside()
    if current_page is not None:
        raw_pages.append(current_page)

    if not raw_pages:
        raise ValueError("planners-doc/2 by-page.md contains zero `##` pages")

    pages = []
    for idx, entry in enumerate(raw_pages, start=1):
        body_lines, sources_text = _split_trailing_sources(entry["lines"])
        sections = {"正文": [], "口播": [], "制作": []}
        active_sec = None
        seen_any_h3 = False
        stray_lead_in = []
        for line, in_fence in body_lines:
            heading = None if in_fence else _ATX_HEADING_RE.match(line)
            if heading and len(heading.group(1)) == 3:
                seen_any_h3 = True
                name = heading.group(2).strip()
                if name in sections:
                    active_sec = name
                else:
                    active_sec = None
                    warn(
                        f"WARNING [bypage_non_triad_section] Page {idx} ({entry['title']}): "
                        f"unrecognized section '### {name}' (only ### 正文, ### 口播, ### 制作 are recognized); "
                        "section content ignored"
                    )
            elif active_sec:
                sections[active_sec].append(line)
            elif not seen_any_h3 and line.strip():
                stray_lead_in.append(line.strip())

        if stray_lead_in:
            preview = " / ".join(stray_lead_in)[:120]
            warn(
                f"WARNING [bypage_stray_lead_in] Page {idx} ({entry['title']}): "
                f"stray lead-in content before ### 正文/口播/制作 ignored: {preview}"
            )

        content_text = "\n".join(sections["正文"]).strip()
        spoken_text = "\n".join(sections["口播"]).strip()
        prod_text = "\n".join(sections["制作"]).strip()
        source_assets = _collect_page_assets((content_text, prod_text), asset_by_name)
        if not content_text and not source_assets:
            raise ValueError(f"Page {idx} ({entry['title']}) has empty ### 正文 and no image assets")

        pages.append({
            "page_key": f"p{idx:02d}",
            "mode": "读",
            "chapter": entry["chapter"],
            "title": entry["title"],
            "content": content_text,
            "copy_confirmed": True,
            "notes": spoken_text,
            "production_notes": prod_text,
            "sources": sources_text,
            "source_assets": source_assets,
        })

    return {
        "project": meta.get("project") or "",
        "source_path": normalized_source_path,
        "source_assets_path": f"{INTERNAL_ROOT}/00_project/source/source_assets.json",
        "pages": pages,
    }


def _node_binary():
    """Resolve Node.js via planners-review-core's shared host helper."""
    review_core = resolve_module("planners-review-core")
    lib_dir = str(review_core / "scripts" / "lib")
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    import review_host  # noqa: E402
    return review_host.node_binary()


def _run_node_validator(cli_path, args, label):
    """Run a Node validator CLI that emits JSON on exit 0/1 and raise ValueError on failure."""
    proc = subprocess.run(
        [_node_binary(), str(cli_path), *args],
        capture_output=True,
        text=True,
    )
    raw = (proc.stdout or "").strip()
    if proc.returncode not in (0, 1):
        detail = (proc.stderr or raw or f"exit {proc.returncode}").strip()
        raise ValueError(f"{label} failed to run: {detail}")
    try:
        receipt = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"{label} returned non-JSON output: {raw[:400]}") from exc
    if proc.returncode != 0 or not receipt.get("valid"):
        errors = receipt.get("errors") or []
        summary = "; ".join(
            f"[{e.get('code', 'error')}] {e.get('message', '')}".strip()
            for e in errors
        ) or (proc.stderr or raw)
        raise ValueError(f"{label} rejected input: {summary}")
    return receipt


def validate_sibling_fact_audit(source_path, source_bytes):
    """Verify sibling `fact-audit.json` via `planners-fact-check` gate when present."""
    audit_path = source_path.parent / "fact-audit.json"
    if not audit_path.is_file():
        return {"present": False}

    gate_cli = module_script("planners-fact-check", "scripts/validate-fact-audit.mjs")
    _run_node_validator(gate_cli, [str(audit_path), "--gate"], f"planners-fact-check ({audit_path.name})")

    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    artifact = audit.get("artifact") or {}
    recorded_path = artifact.get("path")
    if recorded_path and (audit_path.parent / recorded_path).resolve() != source_path.resolve():
        raise ValueError(
            f"Sibling fact-audit.json binds {recorded_path} instead of current {source_path.name} "
            "(sha256 mismatch); re-run planners-fact-check before handing off to planners-ppt-hell"
        )
    clean_sha = _hash_artifact_bytes(source_path, source_bytes)
    raw_sha = hashlib.sha256(source_bytes).hexdigest()
    recorded_sha = artifact.get("sha256")
    strict_mode = audit.get("contract_version") == "fact-audit/1.1.0"
    if recorded_sha != clean_sha and not (not strict_mode and recorded_sha == raw_sha):
        raise ValueError(
            f"Sibling fact-audit.json does not bind current {source_path.name} (sha256 mismatch); "
            "re-run planners-fact-check before handing off to planners-ppt-hell"
        )
    blocking = [
        f"{s.get('id', '?')}:{s.get('verdict')}"
        for s in (audit.get("suspects") or [])
        if s.get("verdict") in ("confirmed", "no_source", "pending")
    ]
    if blocking:
        raise ValueError(
            f"Sibling fact-audit.json has blocking/unresolved verdicts ({', '.join(blocking)}); "
            "resolve in planners-bypage before initializing PPT project"
        )
    return {
        "present": True,
        "path": str(audit_path),
        "sha256": sha256_file(audit_path),
        "checker": audit.get("checker"),
        "suspect_count": len(audit.get("suspects") or []),
    }


def validate_sibling_assets_manifest(source_path):
    """Verify sibling `<doc>.assets.json` (`doc-assets/1`) when present alongside `by-page.md`."""
    manifest_path = (
        source_path.with_suffix(".assets.json")
        if source_path.suffix
        else Path(f"{source_path}.assets.json")
    )
    if not manifest_path.is_file():
        return {"present": False}

    assets_cli = module_script("planners-md", "scripts/planners-md.mjs")
    _run_node_validator(
        assets_cli,
        ["validate-assets", str(source_path), "--manifest", str(manifest_path)],
        f"doc-assets/1 ({manifest_path.name})",
    )
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {
        "present": True,
        "path": str(manifest_path),
        "sha256": sha256_file(manifest_path),
        "asset_count": len(manifest_data.get("assets") or []),
    }


def _write_manifest_state(staging, canvas=None, upstream=None):
    """写入项目清单与画幅配置。"""
    path = staging / INTERNAL_ROOT / "00_project" / "page_manifest.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["route"] = "slides"
    state["canvas"] = (canvas or Canvas()).as_dict()
    if upstream is not None:
        state["input_kind"] = "bypage-doc"
        state["upstream"] = upstream
    else:
        state["input_kind"] = "standalone"
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _path_error(parser, label, raw, resolved):
    """路径类报错要说清它是相对哪个目录解析出来的。"""
    where = "绝对路径" if Path(raw).expanduser().is_absolute() else "相对路径"
    parser.error(
        f"{label} not found: {resolved}\n"
        f"  （{label} 收到的是{where} {str(raw)!r}；相对路径按当前工作目录解析，"
        f"当前工作目录是 {Path.cwd()}。建议提供绝对路径。）"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Initialize a Planner's PPT Hell project scaffold."
    )
    parser.add_argument("project_dir", help="Project output directory")
    parser.add_argument("--source", required=True, help="Source Markdown, DOC, or DOCX path")
    parser.add_argument("--width", type=int, default=Canvas().width, help="Project canvas width in SVG pixels")
    parser.add_argument("--height", type=int, default=Canvas().height, help="Project canvas height in SVG pixels")
    args = parser.parse_args()
    try:
        canvas = Canvas(args.width, args.height)
    except ValueError as exc:
        parser.error(str(exc))

    source = Path(args.source).expanduser().resolve()
    if not source.is_file():
        _path_error(parser, "--source", args.source, source)

    root = Path(args.project_dir).expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        parser.error(f"project directory is not empty; resume it instead of re-initializing: {root}")
    root.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{root.name}.init-", dir=str(root.parent)))

    try:
        for dir_path in CANONICAL_DIRS:
            (staging / dir_path).mkdir(parents=True, exist_ok=True)

        for rel_path, text in STARTER_FILES.items():
            (staging / rel_path).write_text(text, encoding="utf-8")

        source_root = staging / INTERNAL_ROOT / "00_project" / "source"
        upstream_binding = None
        bypage_warnings = []
        try:
            source_manifest = prepare_source_material(staging, source, source_root)
            normalized_text = (staging / source_manifest["normalized_source"]).read_text(encoding="utf-8")
            parsed_bypage = parse_bypage_doc(
                normalized_text,
                source_manifest,
                source_manifest["normalized_source"],
                warnings=bypage_warnings,
            )
            if parsed_bypage is not None:
                source_bytes = source.read_bytes()
                audit_info = validate_sibling_fact_audit(source, source_bytes)
                assets_info = validate_sibling_assets_manifest(source)
                page_content = parsed_bypage
                upstream_binding = {
                    "contract": "planners-doc/2",
                    "doc": "by-page",
                    "source_path": str(source),
                    "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                    "fact_audit": audit_info,
                    "assets_manifest": assets_info,
                }
                if bypage_warnings:
                    upstream_binding["parse_warnings"] = bypage_warnings
            else:
                page_content = {
                    "project": "",
                    "source_path": source_manifest["normalized_source"],
                    "source_assets_path": f"{INTERNAL_ROOT}/00_project/source/source_assets.json",
                    "pages": [],
                }
        except (OSError, UnicodeError, ValueError) as exc:
            for msg in bypage_warnings:
                print(msg, file=sys.stderr)
            parser.error(str(exc))

        for msg in bypage_warnings:
            print(msg, file=sys.stderr)

        (staging / INTERNAL_ROOT / "01_content" / "page_content.json").write_text(
            json.dumps(page_content, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        _write_manifest_state(staging, canvas, upstream=upstream_binding)

        if root.exists():
            root.rmdir()
        os.replace(staging, root)
    finally:
        if staging.exists():
            shutil.rmtree(staging)

    print(f"Initialized project at: {root.resolve()}")
    print("User-facing deliverables:")
    print("  02_visual_review.html")
    print("Internal workspace:")
    for d in CANONICAL_DIRS:
        print(f"  {d}/")
    for rel_path in STARTER_FILES:
        print(f"  {rel_path}")


if __name__ == "__main__":
    main()
