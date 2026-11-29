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


_DOC_ANCHOR_RE = re.compile(r"\n?<!--\s*b:[A-Za-z0-9_.-]+\s*-->[ \t]*")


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


def _split_trailing_sources(page_lines):
    """Separate trailing contiguous `>` citation blockquotes at page end from section body lines."""
    end = len(page_lines)
    while end > 0 and not page_lines[end - 1].strip():
        end -= 1
    first_quote = end
    idx = end - 1
    saw_quote = False
    while idx >= 0:
        line = page_lines[idx]
        if line.lstrip().startswith(">"):
            saw_quote = True
            first_quote = idx
            idx -= 1
        elif not line.strip() and saw_quote:
            idx -= 1
        else:
            break
    if not saw_quote:
        return page_lines, ""
    sources = "\n".join(line.strip() for line in page_lines[first_quote:end] if line.strip())
    return page_lines[:first_quote], sources


def _collect_page_assets(raw_segments, asset_by_name):
    """Find registered asset IDs referenced by Markdown image syntax in page segments."""
    found = []
    for seg in raw_segments:
        for match in IMAGE_RE.finditer(seg):
            raw_ref = match.group(2).strip()
            ref = raw_ref[1:-1] if raw_ref.startswith("<") and raw_ref.endswith(">") else raw_ref
            if re.match(r"^(?:https?:)?//", ref):
                continue
            aid = asset_by_name.get(Path(ref).name)
            if aid and aid not in found:
                found.append(aid)
    return found


def parse_bypage_doc(normalized_text, source_manifest, normalized_source_path):
    """Parse normalized `planners-doc/2` (`doc: by-page`) Markdown into `page_content.json`, or None."""
    meta, body = _parse_frontmatter(normalized_text)
    if not meta or meta.get("contract") != "planners-doc/2" or meta.get("doc") != "by-page":
        return None

    clean_body = _DOC_ANCHOR_RE.sub("", body)
    asset_by_name = {
        Path(a["normalized_path"]).name: a["asset_id"]
        for a in source_manifest.get("assets", [])
        if not a.get("external") and a.get("normalized_path")
    }

    chapters = []
    raw_pages = []
    current_chapter = ""
    current_page = None

    for line in clean_body.splitlines():
        if line.startswith("# ") and not line.startswith("##"):
            current_chapter = line[2:].strip()
            chapters.append(current_chapter)
        elif line.startswith("## ") and not line.startswith("###"):
            if current_page is not None:
                raw_pages.append(current_page)
            current_page = {"chapter": current_chapter, "title": line[3:].strip(), "lines": []}
        elif current_page is not None:
            current_page["lines"].append(line)
    if current_page is not None:
        raw_pages.append(current_page)

    if not raw_pages:
        raise ValueError("planners-doc/2 by-page.md contains zero `##` pages")

    pages = []
    for idx, entry in enumerate(raw_pages, start=1):
        body_lines, sources_text = _split_trailing_sources(entry["lines"])
        sections = {"正文": [], "口播": [], "制作": []}
        active_sec = None
        for line in body_lines:
            if line.startswith("### "):
                name = line[4:].strip()
                active_sec = name if name in sections else None
            elif active_sec:
                sections[active_sec].append(line)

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
    expected_sha = hashlib.sha256(source_bytes).hexdigest()
    if (audit.get("artifact") or {}).get("sha256") != expected_sha:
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

    assets_cli = module_script("planners-review-core", "scripts/validate-doc-assets.mjs")
    _run_node_validator(
        assets_cli,
        [str(source_path), "--manifest", str(manifest_path)],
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
        try:
            source_manifest = prepare_source_material(staging, source, source_root)
            normalized_text = (staging / source_manifest["normalized_source"]).read_text(encoding="utf-8")
            parsed_bypage = parse_bypage_doc(normalized_text, source_manifest, source_manifest["normalized_source"])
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
            else:
                page_content = {
                    "project": "",
                    "source_path": source_manifest["normalized_source"],
                    "source_assets_path": f"{INTERNAL_ROOT}/00_project/source/source_assets.json",
                    "pages": [],
                }
        except (OSError, UnicodeError, ValueError) as exc:
            parser.error(str(exc))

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
