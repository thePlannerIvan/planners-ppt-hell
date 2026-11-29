#!/usr/bin/env python3
"""Publish, list, validate, and apply local template packages (v2 Template Packs)."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_state import template_review_snapshot, template_version  # noqa: E402

SKILL_ROOT = Path(__file__).resolve().parents[2]
LIBRARY_ROOT = SKILL_ROOT / "assets" / "template_library"
DEFAULT_LIBRARY_ROOT = LIBRARY_ROOT

REQUIRED_PACK_FILES = ("tokens.css", "skyline_shell.svg", "SPEC.md")
REQUIRED_PACK_DIRS = ("primitives", "anchors")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


sha256_file = sha256


def slugify(value):
    value = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "-", str(value).strip()).strip("-_")
    return value[:48] or "template"


def package_files(root):
    root = Path(root)
    return sorted(
        path for path in root.rglob("*")
        if path.is_file() and path.name != "manifest.json" and not path.name.startswith(".")
    )


def package_hashes(root):
    root = Path(root)
    return {path.relative_to(root).as_posix(): sha256(path) for path in package_files(root)}


def package_sha256(hashes):
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode("utf-8")).hexdigest()


TOKEN_DECLARATION = re.compile(r"--([A-Za-z0-9_-]+)\s*:\s*([^;]+);")
TOKEN_REFERENCE = re.compile(r"var\(\s*--([A-Za-z0-9_-]+)")


def token_declarations(text):
    return {name: value.strip() for name, value in TOKEN_DECLARATION.findall(text or "")}


def quality_issues(pack_dir):
    """新包的硬质量：tokens 是合法单值、SPEC 没有空表格单元格、版式有预览与 primitive。"""
    pack_dir = Path(pack_dir)
    issues = []
    tokens_path = pack_dir / "tokens.css"
    declarations = token_declarations(tokens_path.read_text(encoding="utf-8")) if tokens_path.is_file() else {}
    for name, value in declarations.items():
        if not value:
            issues.append(f"tokens.css: --{name} has an empty value")
        if re.search(r"\d+\s*(?:px|pt|em|rem|%)?\s*[-–]\s*\d+", value):
            issues.append(f"tokens.css: --{name} looks like a range ({value!r}); tokens must be single values")
    spec_path = pack_dir / "SPEC.md"
    if spec_path.is_file():
        spec = spec_path.read_text(encoding="utf-8")
        if re.search(r"\|\s*\|\s*\|", spec):
            issues.append("SPEC.md has empty table cells")
    primitives = sorted((pack_dir / "primitives").glob("*.svg")) if (pack_dir / "primitives").is_dir() else []
    for primitive in primitives:
        undefined = sorted({ref for ref in TOKEN_REFERENCE.findall(primitive.read_text(encoding="utf-8", errors="ignore"))
                            if ref not in declarations})
        if undefined:
            issues.append(f"{primitive.name} references undefined tokens: {undefined}")
    layouts_path = pack_dir / "layouts.json"
    if layouts_path.is_file():
        try:
            document = json.loads(layouts_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return issues + ["layouts.json is not valid JSON"]
        items = document.get("layouts") if isinstance(document, dict) else None
        if not isinstance(items, list) or not items:
            issues.append("layouts.json has no layouts")
            return issues
        seen = set()
        referenced = set()
        for item in items:
            layout_id = str(item.get("layout_id") or "") if isinstance(item, dict) else ""
            if not layout_id:
                issues.append("layouts.json has a layout without layout_id")
                continue
            if layout_id in seen:
                issues.append(f"layouts.json duplicates layout_id: {layout_id}")
            seen.add(layout_id)
            preview = str(item.get("preview") or "")
            primitive = str(item.get("primitive") or "")
            if preview and not (pack_dir / preview).is_file():
                issues.append(f"layout {layout_id} declares a missing preview: {preview}")
            if primitive:
                referenced.add(primitive)
                if not (pack_dir / primitive).is_file():
                    issues.append(f"layout {layout_id} declares a missing primitive: {primitive}")
            else:
                issues.append(f"layout {layout_id} has no primitive")
        for primitive in primitives:
            relative = primitive.relative_to(pack_dir).as_posix()
            if relative not in referenced:
                issues.append(f"primitive is not declared by layouts.json: {relative}")
    return issues


def validate_pack_dir(pack_dir, check_manifest_hashes=False, strict=False):
    """Validate a v2 4-piece multimodal template pack (`tokens.css`, `skyline_shell.svg`, `primitives/*.svg`, `SPEC.md` + `anchors/`)."""
    pack_dir = Path(pack_dir).resolve()
    issues = []
    if not pack_dir.is_dir():
        return {"valid": False, "issues": [f"Directory not found: {pack_dir}"]}

    for req_file in REQUIRED_PACK_FILES:
        if not (pack_dir / req_file).is_file():
            issues.append(f"Missing required file: {req_file}")

    for req_dir in REQUIRED_PACK_DIRS:
        if not (pack_dir / req_dir).is_dir():
            issues.append(f"Missing required directory: {req_dir}/")

    primitives = sorted((pack_dir / "primitives").glob("*.svg")) if (pack_dir / "primitives").is_dir() else []
    if not primitives:
        issues.append("Expected at least 1 representative SVG in primitives/")

    anchors = sorted((pack_dir / "anchors").glob("*.png")) if (pack_dir / "anchors").is_dir() else []
    if len(anchors) < 1:
        issues.append("Expected at least 1 reference PNG in anchors/")

    tokens_path = pack_dir / "tokens.css"
    if tokens_path.is_file():
        tokens_text = tokens_path.read_text(encoding="utf-8")
        if ":root" not in tokens_text or "--" not in tokens_text:
            issues.append("tokens.css must define :root CSS custom properties (--*)")
    if strict:
        issues.extend(quality_issues(pack_dir))

    if check_manifest_hashes:
        manifest_path = pack_dir / "manifest.json"
        if not manifest_path.is_file():
            issues.append("Missing manifest.json")
        else:
            manifest = read_json(manifest_path, {})
            actual_hashes = package_hashes(pack_dir)
            if manifest.get("files") != actual_hashes:
                issues.append("manifest.json file hash mismatch")
            if manifest.get("package_sha256") != package_sha256(actual_hashes):
                issues.append("manifest.json package_sha256 mismatch")
            preview = manifest.get("preview")
            if preview and not (pack_dir / preview).is_file():
                issues.append(f"manifest.json declares a missing preview: {preview}")

    return {
        "valid": len(issues) == 0,
        "pack_dir": str(pack_dir),
        "primitive_count": len(primitives),
        "primitives": [p.name for p in primitives],
        "anchor_count": len(anchors),
        "issues": issues,
    }


def build_manifest(pack_dir, template_id, name, description="", is_default=False, palette_summary=None, scenarios=None):
    pack_dir = Path(pack_dir).resolve()
    hashes = package_hashes(pack_dir)
    primitives = sorted((pack_dir / "primitives").glob("*.svg"))
    anchors = sorted((pack_dir / "anchors").glob("*.png"))
    preview = ""
    if (pack_dir / "previews" / "full_deck_contact_sheet.png").is_file():
        preview = "previews/full_deck_contact_sheet.png"
    elif anchors:
        preview = f"anchors/{anchors[0].name}"

    manifest = {
        "schema": "planner.multimodal-template-pack.v2",
        "template_id": template_id,
        "name": name,
        "description": description,
        "status": "candidate",
        "is_default": bool(is_default),
        "published_at": datetime.now(timezone.utc).isoformat(),
        "canvas_size": ET.parse(pack_dir/'skyline_shell.svg').getroot().get('viewBox',''),
        "four_piece_contract": {
            "tokens_css": "tokens.css",
            "skyline_shell_svg": "skyline_shell.svg",
            "primitives": [f"primitives/{p.name}" for p in primitives],
            "spec_md": "SPEC.md",
            "anchors": [f"anchors/{a.name}" for a in anchors],
            **({"layouts_json": "layouts.json", "layout_count": len(read_json(pack_dir / "layouts.json", {}).get("layouts", []))}
               if (pack_dir / "layouts.json").is_file() else {}),
        },
        "palette_summary": palette_summary or {},
        "recommended_scenarios": scenarios or [],
        "preview": preview,
        "files": hashes,
        "package_sha256": package_sha256(hashes),
    }
    (pack_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def list_templates(library_root=None):
    lib_root = Path(library_root).resolve() if library_root else LIBRARY_ROOT
    items = []
    if lib_root.is_dir():
        for manifest_path in sorted(lib_root.glob("*/manifest.json")):
            data = read_json(manifest_path, {})
            if data.get("status") != "approved":
                continue
            if data.get("schema") != "planner.multimodal-template-pack.v2" and "four_piece_contract" not in data:
                continue
            entry = {
                "template_id": data.get("template_id", manifest_path.parent.name),
                "name": data.get("name", manifest_path.parent.name),
                "schema": data.get("schema", "planner.multimodal-template-pack.v2"),
                "mode": data.get("mode", "multimodal-pack"),
                "is_default": data.get("is_default") is True,
                "published_at": data.get("published_at", ""),
                "preview": str(manifest_path.parent / data.get("preview", "")) if data.get("preview") else "",
                "description": data.get("description", ""),
                "primitive_count": len(data.get("four_piece_contract", {}).get("primitives", [])),
                "primitives": data.get("four_piece_contract", {}).get("primitives", []),
                "palette_summary": data.get("palette_summary", {}),
                "recommended_scenarios": data.get("recommended_scenarios", []),
            }
            items.append(entry)
    return sorted(items, key=lambda item: (not item.get("is_default"), item.get("name", "")))


def require_approved_feedback(project):
    import template_feedback
    intake = template_feedback.consume(project.parents[1])
    if not intake or intake['stale'] or intake['errors']:
        raise ValueError('template package requires valid human approval of the current package')
    feedback = read_json(project / "template_feedback.json", {})
    if feedback.get("approved") is not True:
        raise ValueError("template package cannot be published without human approval")
    if not str(feedback.get("template_name", "")).strip():
        raise ValueError("approved template feedback requires template_name")
    if not feedback.get("layouts") or not all(item.get("approved") is True for item in feedback.get("layouts", {}).values()):
        raise ValueError("approved template feedback requires every abstract layout to be marked Yes")
    provenance = feedback.get("provenance", {})
    project_root = project.parents[1]
    snapshot = template_review_snapshot(project_root)
    if not snapshot or str(feedback.get("review_id", "")) != str(snapshot.get("review_id", "")):
        raise ValueError("template approval is not bound to the current review page; rerun template-review and decide again")
    if snapshot.get('template_version') != template_version(project_root):
        raise ValueError('template approval is stale after package changes')
    if set(feedback['layouts']) != set(snapshot.get('layouts', [])):
        raise ValueError('template approval must cover the exact current package layout set')
    review_html = project_root / "00_template_review.html"
    source = provenance.get("source")
    if source != "template_review_page" or not review_html.is_file() or provenance.get("html_sha256") != sha256(review_html):
        raise ValueError("template approval is not bound to the current review page HTML")
    if not (project / 'template_pack').is_dir():
        raise ValueError("template approval requires a v2 template_pack directory")
    if provenance.get('template_package_sha256') != template_feedback.package_hashes(project_root):
        raise ValueError('template approval is not bound to the current template_pack package')
    return feedback


def publish_template(project_root, template_id="", name="", description="", library_root=None, replace=False):
    """Publish a v2 4-piece multimodal template pack from `<project_root>/_internal/00_project/template_pack`."""
    project_root = Path(project_root).resolve()
    lib_root = Path(library_root).resolve() if library_root else LIBRARY_ROOT
    source_pack = project_root / "_internal" / "00_project" / "template_pack"
    validation = validate_pack_dir(source_pack, check_manifest_hashes=False, strict=True)
    if not validation["valid"]:
        raise ValueError(f"Project template_pack is incomplete: {validation['issues']}")

    feedback = require_approved_feedback(project_root/'_internal/00_project')
    final_name = name or feedback.get("template_name") or project_root.name
    final_id = template_id or slugify(final_name)

    dest = (lib_root / final_id).resolve()
    if dest.parent != lib_root.resolve(): raise ValueError('template ID must stay within library root')
    if dest.exists() and not replace:
        raise ValueError('template already exists; explicit --replace preserves the old package in .history')
    lib_root.mkdir(parents=True, exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=f'.{final_id}.',dir=lib_root))
    backup=None
    try:
        shutil.copytree(source_pack,staging,dirs_exist_ok=True)
        # Recheck copied bytes so a package changed during publishing cannot inherit approval.
        if package_hashes(staging)!=package_hashes(source_pack):
            raise ValueError('template package changed during publishing')
        approved_hashes={str((source_pack/rel).relative_to(project_root)):value
                         for rel,value in package_hashes(staging).items()}
        if approved_hashes!=feedback['provenance']['template_package_sha256']:
            raise ValueError('staged package differs from approved package')
        result=build_manifest(staging,template_id=final_id,name=final_name,
                              description=description or feedback.get('overall_feedback',''))
        result['status']='approved'
        result['approval']={'review_id':feedback['review_id'],
                            'template_version':template_version(project_root)}
        (staging/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if dest.exists():
            history=lib_root/'.history'/final_id
            history.mkdir(parents=True,exist_ok=True)
            backup=history/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            dest.rename(backup)
        try: staging.rename(dest)
        except OSError:
            if backup: backup.rename(dest)
            raise
        return result
    finally:
        if staging.exists(): shutil.rmtree(staging)


def publish(project_root, template_id="", name="", description="", library_root=None, replace=False):
    return publish_template(
        project_root,
        template_id=template_id,
        name=name,
        description=description,
        library_root=library_root,
        replace=replace,
    )


def apply_template(project_root, template_id, library_root=None):
    project_root = Path(project_root).resolve()
    lib_root = Path(library_root).resolve() if library_root else LIBRARY_ROOT.resolve()
    source = (lib_root / template_id).resolve()
    if source.parent != lib_root or not source.is_dir():
        raise ValueError(f"unknown template_id: {template_id}")
    manifest = read_json(source / "manifest.json", {})
    if manifest.get("status") != "approved" or manifest.get("template_id") != template_id:
        raise ValueError("template library manifest is invalid")
    if manifest.get("schema") != "planner.multimodal-template-pack.v2" and "four_piece_contract" not in manifest:
        raise ValueError(f"template '{template_id}' is not a valid v2 template pack")

    target = project_root / "_internal" / "00_project" / "template_pack"
    target.parent.mkdir(parents=True, exist_ok=True)
    provenance = target.parent / "template_library_source.json"
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.apply-') as tmp:
        stage = Path(tmp)
        pack = stage / 'new'
        shutil.copytree(source, pack)
        validation = validate_pack_dir(pack, check_manifest_hashes=True)
        if not validation['valid'] or read_json(pack / 'manifest.json') != manifest:
            raise ValueError(f"Template pack '{template_id}' failed validation or changed during copy: {validation['issues']}")
        metadata = stage / 'source.json'
        shutil.copyfile(pack / 'manifest.json', metadata)
        # Keep the old pack outside the temporary directory until both commits succeed.
        backup = stage.with_name(stage.name + '-previous')
        previous = target.exists()
        if previous:
            target.rename(backup)
        try:
            pack.rename(target)
            try:
                metadata.replace(provenance)
            except OSError:
                target.rename(pack)
                raise
        except OSError:
            if previous:
                backup.rename(target)
            raise
        if previous:
            shutil.rmtree(backup)
    return {
        "applied_template_id": template_id,
        "target_dir": str(target),
        "primitives": manifest.get("four_piece_contract", {}).get("primitives", []),
    }


def refresh_template(template_id, library_root=None):
    """直接修改库模板包（如增删 primitives / 改 SPEC / 改 tokens）后，同步元数据并重算 manifest 哈希。"""
    lib_root = Path(library_root).resolve() if library_root else LIBRARY_ROOT.resolve()
    candidate = Path(template_id)
    if candidate.is_dir() and (candidate / "manifest.json").is_file():
        pack_dir = candidate.resolve()
    else:
        pack_dir = (lib_root / str(template_id)).resolve()
        if pack_dir.parent != lib_root:
            raise ValueError("template ID must stay within library root")
    if not pack_dir.is_dir():
        raise ValueError(f"unknown template_id: {template_id}")
    manifest_path = pack_dir / "manifest.json"
    manifest = read_json(manifest_path, None)
    if not isinstance(manifest, dict):
        raise ValueError(f"Missing or invalid manifest.json in {pack_dir}")

    if manifest.get("schema") != "planner.multimodal-template-pack.v2" and "four_piece_contract" not in manifest:
        raise ValueError(f"Template pack '{pack_dir.name}' is not a v2 template pack")

    validation = validate_pack_dir(pack_dir, check_manifest_hashes=False, strict=False)
    if not validation["valid"]:
        raise ValueError(f"Template pack '{pack_dir.name}' is invalid: {validation['issues']}")
    contract = dict(manifest.get("four_piece_contract") or {})
    primitives = sorted((pack_dir / "primitives").glob("*.svg"))
    anchors = sorted((pack_dir / "anchors").glob("*.png"))
    contract.update({
        "tokens_css": "tokens.css",
        "skyline_shell_svg": "skyline_shell.svg",
        "primitives": [f"primitives/{p.name}" for p in primitives],
        "spec_md": "SPEC.md",
        "anchors": [f"anchors/{a.name}" for a in anchors],
    })
    layouts_path = pack_dir / "layouts.json"
    if layouts_path.is_file():
        layouts_doc = read_json(layouts_path, {})
        layouts_list = layouts_doc.get("layouts", []) if isinstance(layouts_doc, dict) else []
        contract["layouts_json"] = "layouts.json"
        contract["layout_count"] = len(layouts_list)
    else:
        contract.pop("layouts_json", None)
        contract.pop("layout_count", None)
    manifest["four_piece_contract"] = contract

    hashes = package_hashes(pack_dir)
    manifest["files"] = hashes
    manifest["package_sha256"] = package_sha256(hashes)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "template_id": manifest.get("template_id", pack_dir.name),
        "schema": manifest.get("schema", ""),
        "files": len(hashes),
        "package_sha256": manifest["package_sha256"],
        "primitives": len(manifest["four_piece_contract"]["primitives"]),
    }


def verify_library(library_root=None):
    """发布前体检：库里的每个包都要符合 v2 Template Pack 契约且通过 `check_manifest_hashes=True`。

    每发布一次模板库，包的内容就可能动一次；哈希不重算，`apply` 会在第一个用它的项目上硬失败。
    这个函数是那条规则的唯一入口：CLI 的 `verify` 和测试都调它，不要各写一份遍历。
    """
    lib_root = Path(library_root).resolve() if library_root else LIBRARY_ROOT.resolve()
    packs = []
    if lib_root.is_dir():
        for manifest_path in sorted(lib_root.glob("*/manifest.json")):
            pack_dir = manifest_path.parent
            manifest = read_json(manifest_path, {})
            is_v2 = (manifest.get("schema") == "planner.multimodal-template-pack.v2"
                     or "four_piece_contract" in manifest)
            if not is_v2:
                issues = [f"Unsupported legacy template schema: {manifest.get('schema') or 'missing'}"]
            else:
                issues = validate_pack_dir(pack_dir, check_manifest_hashes=True)["issues"]
            packs.append({
                "template_id": pack_dir.name,
                "schema": manifest.get("schema", ""),
                "valid": not issues,
                "issues": issues,
                "files": len(manifest.get("files", {})),
            })
    return {
        "valid": bool(packs) and all(p["valid"] for p in packs),
        "library_root": str(lib_root),
        "packs": packs,
    }


def main():
    parser = argparse.ArgumentParser(description="Manage Planner's local approved template library")
    sub = parser.add_subparsers(dest="command", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--library-root", default=None)

    p_val = sub.add_parser("validate")
    p_val.add_argument("pack_dir")
    p_val.add_argument("--check-hashes", action="store_true")
    p_val.add_argument("--strict", action="store_true", help="Also enforce token/SPEC/layouts quality")

    p_pub = sub.add_parser("publish")
    p_pub.add_argument("project_dir")
    p_pub.add_argument("--template-id", default="")
    p_pub.add_argument("--name", default="")
    p_pub.add_argument("--description", default="")
    p_pub.add_argument("--library-root", default=None)
    p_pub.add_argument('--replace',action='store_true',help='Replace this ID and preserve the old package in .history')

    p_verify = sub.add_parser("verify", help="发布前体检：逐包核对 manifest 哈希与 preview")
    p_verify.add_argument("--library-root", default=None)

    p_refresh = sub.add_parser("refresh", help="直接修改库模板包后同步原语列表并重算 manifest.json 哈希")
    p_refresh.add_argument("template_id", help="模板 ID 或模板包目录路径")
    p_refresh.add_argument("--library-root", default=None)

    p_app = sub.add_parser("apply")
    p_app.add_argument("project_dir")
    p_app.add_argument("--template-id", required=True)
    p_app.add_argument("--library-root", default=None)

    args = parser.parse_args()
    if args.command == "list":
        result = list_templates(args.library_root)
    elif args.command == "validate":
        result = validate_pack_dir(args.pack_dir, check_manifest_hashes=args.check_hashes, strict=args.strict)
        if not result["valid"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)
    elif args.command == "verify":
        result = verify_library(args.library_root)
        if not result["valid"]:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(1)
    elif args.command == "refresh":
        result = refresh_template(args.template_id, library_root=args.library_root)
    elif args.command == "publish":
        result = publish(args.project_dir, template_id=args.template_id, name=args.name,
                         description=args.description, library_root=args.library_root,replace=args.replace)
    else:
        result = apply_template(args.project_dir, args.template_id, library_root=args.library_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
