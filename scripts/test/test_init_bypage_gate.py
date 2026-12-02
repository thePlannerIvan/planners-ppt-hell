"""Seam 1 tests: Planner's Desk v3 backend manifest & planners-doc/2 intake gates."""
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
INIT_SCRIPT = SCRIPTS_DIR / "init_svg_project.py"
STORE_SCRIPT = SCRIPTS_DIR / "workbench_store.py"
MANIFEST_PATH = SKILL_ROOT / "review-backend.json"


def _png_bytes(width=32, height=18):
    raw = b"".join(b"\x00" + b"\x22\x66\xaa" * width for _ in range(height))

    def chunk(kind, payload):
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


class ReviewBackendManifestTests(unittest.TestCase):
    def test_review_backend_manifest_and_store_cli_contract(self):
        self.assertTrue(MANIFEST_PATH.is_file(), f"Missing {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("contract"), "review-backend/1")
        self.assertEqual(manifest.get("backend_id"), "svg-workbench/1")
        self.assertEqual(manifest.get("runner"), "python3")
        self.assertEqual(manifest.get("entry"), "scripts/workbench_store.py")
        self.assertEqual(manifest.get("args"), ["--command-json", "--browser"])
        self.assertEqual(
            manifest.get("model_only_routes"),
            ["save_model", "add_page", "delete_page", "checkout", "resolve"],
        )
        self.assertEqual(manifest.get("max_input_bytes"), 16777216)
        entry_path = (SKILL_ROOT / manifest["entry"]).resolve()
        self.assertTrue(entry_path.is_file())
        self.assertIn(SKILL_ROOT.resolve(), entry_path.parents)

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "brief.md"
            source.write_text("# Direct Brief\nA direct brief.\n", encoding="utf-8")
            proj = root / "proj"
            init_res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(source)],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(init_res.returncode, 0)

            store_res = subprocess.run(
                [sys.executable, str(entry_path), "--root", str(proj), *manifest["args"]],
                input=json.dumps({"op": "state"}),
                capture_output=True, text=True,
            )
            self.assertEqual(store_res.returncode, 0, store_res.stderr)
            payload = json.loads(store_res.stdout)
            self.assertTrue(payload.get("ok"))

    def test_init_stdout_lists_only_workbench_deliverable_without_pptx(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "brief.md"
            source.write_text("# Direct Brief\nContent for direct initialization.\n", encoding="utf-8")
            proj = root / "proj"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(source)],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("User-facing deliverables:\n  02_visual_review.html\n", res.stdout)
            self.assertNotIn("final_deck.pptx", res.stdout)


def _write_valid_bypage_bundle(planners_dir, *, include_assets_manifest=True):
    assets_dir = planners_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    img_bytes = _png_bytes()
    img_path = assets_dir / "evidence.png"
    img_path.write_bytes(img_bytes)

    by_page = planners_dir / "by-page.md"
    by_page_text = (
        "---\ncontract: planners-doc/2\ndoc: by-page\nproject: GateTest\n---\n\n"
        "# 一、结论\n\n"
        "## 复购率达到 65%\n\n"
        "### 正文\n\n"
        "调研样本 120 人中 78 人愿意复购，占比 65%。\n\n"
        "![证据图](assets/evidence.png)\n\n"
        "### 口播\n\n"
        "重点看复购意图。\n\n"
        "### 制作\n\n"
        "- 图与核心数据居中并列。\n\n"
        "> 消费者调研报告 P12（2026-11）。\n"
    )
    by_page.write_text(by_page_text, encoding="utf-8")

    source_index_path = planners_dir / "source-index.json"
    source_index = {
        "contract_version": "source-index/2.1.0",
        "source_root": ".",
        "index_sha256": None,
        "sources": [],
        "blind_spots": [],
    }
    stamped_sha = _sha256_bytes(
        json.dumps(source_index, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    source_index["index_sha256"] = stamped_sha
    source_index_path.write_text(json.dumps(source_index, ensure_ascii=False, indent=2), encoding="utf-8")

    audit_path = planners_dir / "fact-audit.json"
    audit_payload = {
        "contract_version": "fact-audit/1.0.0",
        "artifact": {"path": "by-page.md", "sha256": _sha256_bytes(by_page_text.encode("utf-8"))},
        "source_index": {"path": "source-index.json", "index_sha256": stamped_sha, "read_at": "2026-11-29"},
        "checker": "test-checker",
        "blind_spots": [],
        "suspects": [
            {
                "id": "s1",
                "surface": "占比 65%",
                "kind": "miscalc",
                "class": "derived",
                "verdict": "correct",
                "location": {"page": 1},
            }
        ],
    }
    audit_path.write_text(json.dumps(audit_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    assets_manifest_path = planners_dir / "by-page.assets.json"
    if include_assets_manifest:
        assets_manifest = {
            "contract": "doc-assets/1",
            "doc": "by-page.md",
            "assets": [
                {
                    "path": "assets/evidence.png",
                    "kind": "bitmap",
                    "sha256": _sha256_bytes(img_bytes),
                    "bytes": len(img_bytes),
                    "anchors": [],
                    "alt": "证据图",
                }
            ],
        }
        assets_manifest_path.write_text(json.dumps(assets_manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "by_page": by_page,
        "by_page_text": by_page_text,
        "source_index_path": source_index_path,
        "source_index": source_index,
        "audit_path": audit_path,
        "audit_payload": audit_payload,
        "assets_manifest_path": assets_manifest_path,
        "img_path": img_path,
    }


class BypageIntakeGateTests(unittest.TestCase):
    def test_valid_bypage_bundle_succeeds_and_omits_pptx_hint(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")
            proj = root / "proj"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("final_deck.pptx", res.stdout)
            manifest = json.loads((proj / "_internal/00_project/page_manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["upstream"]["fact_audit"]["present"])
            self.assertTrue(manifest["upstream"]["assets_manifest"]["present"])

    def test_fact_check_gate_blocks_source_index_mismatch_and_agent_caveat(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")
            # 1) source_index index_sha256 mismatch caught by planners-fact-check --gate
            si = dict(bundle["source_index"])
            si["index_sha256"] = "b" * 64
            bundle["source_index_path"].write_text(json.dumps(si, ensure_ascii=False, indent=2), encoding="utf-8")
            bad1 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-si"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad1.returncode, 0)

            # Restore source-index, test non-human accepted_with_caveat caught by --gate
            bundle["source_index_path"].write_text(
                json.dumps(bundle["source_index"], ensure_ascii=False, indent=2), encoding="utf-8"
            )
            audit = json.loads(bundle["audit_path"].read_text(encoding="utf-8"))
            audit["suspects"] = [
                {
                    "id": "s1",
                    "surface": "占比 65%",
                    "kind": "miscalc",
                    "class": "derived",
                    "verdict": "accepted_with_caveat",
                    "decided_by": "agent",
                    "note": "auto accepted",
                    "location": {"page": 1},
                }
            ]
            bundle["audit_path"].write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            bad2 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-caveat"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad2.returncode, 0)

    def test_blocking_verdicts_confirmed_nosource_pending_and_human_caveat(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")

            for idx, suspect in enumerate([
                {"id": "s1", "surface": "占比 65%", "kind": "miscalc", "class": "derived",
                 "verdict": "confirmed", "decided_by": "agent", "note": "必须改为 65.0%"},
                {"id": "s2", "surface": "占比 65%", "kind": "unsourced", "class": "quoted",
                 "verdict": "no_source", "decided_by": "agent", "note": "缺少原始页码"},
                {"id": "s3", "surface": "占比 65%", "kind": "drifting", "class": "quoted",
                 "verdict": "pending"},
            ]):
                audit = json.loads(bundle["audit_path"].read_text(encoding="utf-8"))
                audit["suspects"] = [suspect]
                bundle["audit_path"].write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
                res = subprocess.run(
                    [sys.executable, str(INIT_SCRIPT), str(root / f"proj-block-{idx}"), "--source", str(bundle["by_page"])],
                    capture_output=True, text=True,
                )
                self.assertNotEqual(res.returncode, 0, f"Expected failure for verdict={suspect['verdict']}")

            # Human-approved caveat with non-empty note is allowed through the gate
            audit = json.loads(bundle["audit_path"].read_text(encoding="utf-8"))
            audit["suspects"] = [
                {
                    "id": "s4",
                    "surface": "占比 65%",
                    "kind": "weakened",
                    "class": "quoted",
                    "verdict": "accepted_with_caveat",
                    "decided_by": "human",
                    "note": "样本限定 120 人，保留条件交付",
                }
            ]
            bundle["audit_path"].write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            ok = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-ok-caveat"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_fact_audit_artifact_hash_binding_rejects_stale_or_retargeted_audit(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")

            # Case A: by-page.md edited after audit (sha256 mismatch)
            edited = bundle["by_page_text"].replace("占比 65%", "占比 66%")
            bundle["by_page"].write_text(edited, encoding="utf-8")
            bad1 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-edited"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad1.returncode, 0)

            # Case B: audit.artifact points to another file whose hash matches that other file,
            # but does NOT bind the current by-page.md passed via --source
            other = root / ".planners" / "old-by-page.md"
            other.write_text(bundle["by_page_text"], encoding="utf-8")
            audit = json.loads(bundle["audit_path"].read_text(encoding="utf-8"))
            audit["artifact"] = {
                "path": "old-by-page.md",
                "sha256": _sha256_bytes(bundle["by_page_text"].encode("utf-8")),
            }
            bundle["audit_path"].write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            bad2 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-retargeted"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad2.returncode, 0)
            self.assertIn("sha256 mismatch", bad2.stderr)

    def test_corrupt_or_mismatched_assets_manifest_blocks_initialization(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")

            # 1) Corrupt JSON
            bundle["assets_manifest_path"].write_text("{broken json", encoding="utf-8")
            r1 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-corrupt"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r1.returncode, 0)

            # 2) sha256 mismatch in assets manifest
            bad_manifest = {
                "contract": "doc-assets/1",
                "doc": "by-page.md",
                "assets": [
                    {
                        "path": "assets/evidence.png",
                        "kind": "bitmap",
                        "sha256": "0" * 64,
                        "bytes": bundle["img_path"].stat().st_size,
                        "anchors": [],
                        "alt": "证据图",
                    }
                ],
            }
            bundle["assets_manifest_path"].write_text(json.dumps(bad_manifest), encoding="utf-8")
            r2 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-hash"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r2.returncode, 0)

            # 3) Missing file declared in assets manifest
            bad_manifest["assets"][0]["sha256"] = _sha256_bytes(bundle["img_path"].read_bytes())
            bundle["assets_manifest_path"].write_text(json.dumps(bad_manifest), encoding="utf-8")
            bundle["img_path"].unlink()
            r3 = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-missing-img"), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r3.returncode, 0)

    def test_bypage_without_optional_sibling_manifests_still_succeeds(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners", include_assets_manifest=False)
            bundle["audit_path"].unlink()
            bundle["source_index_path"].unlink()
            proj = root / "proj-no-siblings"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads((proj / "_internal/00_project/page_manifest.json").read_text(encoding="utf-8"))
            self.assertFalse(manifest["upstream"]["fact_audit"]["present"])
            self.assertFalse(manifest["upstream"]["assets_manifest"]["present"])

    def test_bypage_upstream_checked_in_copy_audit_and_frozen_on_snapshot(self):
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        import copy_audit
        import workbench_store as store

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            bundle = _write_valid_bypage_bundle(root / ".planners")
            proj = root / "proj"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(bundle["by_page"])],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            head = store.ensure(proj)
            self.assertEqual(head["upstream"]["contract"], "planners-doc/2")
            self.assertEqual(head["upstream"]["source_path"], str(bundle["by_page"].resolve()))

            page_key = head["order"][0]
            checked = store.commit(proj, {
                "op": "checkout", "operation_id": "op_co", "page_key": page_key,
            })
            doc = json.loads((proj / "_internal/01_content/page_content.json").read_text(encoding="utf-8"))
            page_entry = doc["pages"][0]
            svg_path = Path(checked["candidate"])
            svg_path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
                f'<text x="120" y="160">{page_entry["title"]}</text>'
                '<text x="120" y="260">调研样本 120 人中 78 人愿意复购，占比 65%。</text>'
                '</svg>',
                encoding="utf-8",
            )
            saved = store.commit(proj, {
                "op": "save", "operation_id": "op_save", "page_key": page_key,
                "author": "model", "candidate": str(svg_path), "base_revision": checked["base_revision"],
            })
            self.assertTrue(saved["ok"], saved)

            live_svg = proj / store.VIEW / f"{page_key}.svg"
            audit_ok = copy_audit.audit_copy(proj, doc, page_entry, live_svg)
            self.assertEqual(audit_ok["status"], "matched", audit_ok)
            self.assertEqual(audit_ok.get("source"), str(bundle["by_page"].resolve()))

            original_bypage = bundle["by_page"].read_bytes()
            bundle["by_page"].write_text(bundle["by_page_text"] + "\n篡改内容。\n", encoding="utf-8")
            audit_tampered = copy_audit.audit_copy(proj, doc, page_entry, live_svg)
            self.assertEqual(audit_tampered["status"], "unchecked")
            self.assertIn("Source changed", audit_tampered.get("reason", ""))

            with self.assertRaises(store.StoreError) as caught:
                store.snapshot(proj, purpose="slides")
            self.assertEqual(caught.exception.code, "upstream_changed")

            bundle["by_page"].write_bytes(original_bypage)
            snap = store.snapshot(proj, purpose="slides")
            self.assertTrue(snap["ok"])
            self.assertIn("source_path_snapshot", snap["upstream"])
            frozen_bypage = Path(snap["root"]) / snap["upstream"]["source_path_snapshot"]
            self.assertEqual(frozen_bypage.read_bytes(), original_bypage)
            loaded = store.load_snapshot(proj, snap["path"])
            self.assertEqual(loaded["upstream"]["source_path_snapshot"], snap["upstream"]["source_path_snapshot"])

    def test_fact_audit_v11_with_assets_manifest_and_planners_modules_check(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            planners_dir = root / ".planners"
            sources_dir = planners_dir / "sources"
            assets_dir = planners_dir / "assets"
            sources_dir.mkdir(parents=True, exist_ok=True)
            assets_dir.mkdir(parents=True, exist_ok=True)

            (sources_dir / "survey.md").write_text(
                "消费者调研报告 P12（2026-11）：样本 120 人中 78 人愿意复购。\n", encoding="utf-8"
            )
            img_bytes = _png_bytes()
            (assets_dir / "evidence.png").write_bytes(img_bytes)

            by_page = planners_dir / "by-page.md"
            by_page_text = (
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: GateV11\n---\n\n"
                "# 一、结论\n\n"
                "## 复购意愿超过六成\n\n"
                "### 正文\n\n"
                "调研样本 120 人中 78 人愿意复购，占比 65%。\n\n"
                "![证据图](assets/evidence.png)\n\n"
                "### 口播\n\n"
                "重点看复购意图。\n\n"
                "### 制作\n\n"
                "- 图与核心数据居中并列。\n\n"
                "> 消费者调研报告 P12（2026-11）。\n"
            )
            by_page.write_text(by_page_text, encoding="utf-8")

            fact_check_dir = SKILL_ROOT.parents[1] / "00-system" / "planners-fact-check"
            src_cli = fact_check_dir / "scripts" / "source-index.mjs"
            enum_cli = fact_check_dir / "scripts" / "enumerate-surface.mjs"
            idx_path = planners_dir / "source-index.json"
            surf_path = planners_dir / "surface.json"

            subprocess.run(["node", str(src_cli), "init", str(idx_path), "--source-root", "sources"], check=True, capture_output=True, text=True)
            subprocess.run([
                "node", str(src_cli), "register", str(idx_path),
                "--id", "src-survey", "--path", "survey.md",
                "--kind", "document", "--role", "一手调研", "--provenance", "primary", "--stamp",
            ], check=True, capture_output=True, text=True)
            idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))

            subprocess.run([
                "node", str(enum_cli), str(by_page),
                "--source-index", str(idx_path), "--out", str(surf_path),
            ], check=True, capture_output=True, text=True)
            surf_doc = json.loads(surf_path.read_text(encoding="utf-8"))

            u65 = next(u for u in surf_doc["unmatched_in_sources"] if u["surface"] == "65")
            audit_payload = {
                "contract_version": "fact-audit/1.1.0",
                "artifact": {"path": "by-page.md", "sha256": surf_doc["artifact"]["sha256"]},
                "source_index": {"path": "source-index.json", "index_sha256": idx_doc["index_sha256"], "read_at": "2026-12-02"},
                "surface": {
                    "path": "surface.json",
                    "sha256": surf_doc["surface_sha256"],
                    "unmatched_count": len(surf_doc["unmatched_in_sources"]),
                },
                "checker": "test-v11",
                "checked_at": "2026-12-02",
                "blind_spots": [],
                "suspects": [
                    {
                        "id": u65["id"],
                        "surface": "65",
                        "location": {"line": u65["line"]},
                        "kind": "miscalc",
                        "class": "derived",
                        "check": {
                            "op": "pct", "numerator": 78, "denominator": 120,
                            "reported": "65%", "recomputed": "65%", "agrees": True,
                        },
                        "evidence": {"source_id": "src-survey", "anchor": {"kind": "line", "value": "1"}},
                        "verdict": "correct",
                        "decided_by": "agent",
                        "finding": "78/120=65%",
                    }
                ],
            }
            (planners_dir / "fact-audit.json").write_text(
                json.dumps(audit_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            assets_manifest = {
                "contract": "doc-assets/1",
                "doc": "by-page.md",
                "assets": [
                    {
                        "path": "assets/evidence.png",
                        "kind": "bitmap",
                        "sha256": _sha256_bytes(img_bytes),
                        "bytes": len(img_bytes),
                        "anchors": [],
                        "alt": "证据图",
                    }
                ],
            }
            (planners_dir / "by-page.assets.json").write_text(
                json.dumps(assets_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            proj = root / "proj-v11"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(by_page)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            manifest = json.loads((proj / "_internal/00_project/page_manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["upstream"]["fact_audit"]["present"])
            self.assertTrue(manifest["upstream"]["assets_manifest"]["present"])

        mod_check = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "lib" / "planners_modules.py"), "--check"],
            capture_output=True, text=True,
        )
        self.assertEqual(mod_check.returncode, 0, mod_check.stderr)
        self.assertIn("planners-fact-check", mod_check.stdout)
        self.assertIn("planners-md", mod_check.stdout)
        self.assertNotIn("planners-source-index", mod_check.stdout)

    def test_clean_md_hash_compatibility_between_unanchored_audit_and_anchored_bypage(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            planners_dir = root / ".planners"
            sources_dir = planners_dir / "sources"
            sources_dir.mkdir(parents=True, exist_ok=True)
            (sources_dir / "src.md").write_text("2024 年销量 1200 台。\n", encoding="utf-8")

            pure_md = (
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: CleanHashTest\n---\n\n"
                "# 一、结论\n\n"
                "## 销量突破千台\n\n"
                "### 正文\n\n"
                "2024 年销量 1200 台。\n\n"
                "```markdown\n"
                "示例锚点 <!-- b:deadbeef --> 与 <!-- p:in-fence --> 保留\n"
                "```\n\n"
                "行内示例 `<!-- b:cafebabe -->` 保留。\n\n"
                "### 制作\n\n"
                "- 突出数字。\n\n"
                "> 一手销售台账。\n"
            )
            anchored_md = (
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: CleanHashTest\n---\n\n"
                "# 一、结论 <!-- b:a1b2c3 -->\n\n"
                "## 销量突破千台 <!-- p:p01 -->\n\n"
                "<!-- b:11223344 -->\n"
                "### 正文 <!-- b:22334455 -->\n\n"
                "2024 年销量 1200 台。 <!-- p:p01-b1 --> <!-- b:d4e5f6 -->\n\n"
                "```markdown\n"
                "示例锚点 <!-- b:deadbeef --> 与 <!-- p:in-fence --> 保留\n"
                "```\n"
                "<!-- p:after-fence -->\n\n"
                "行内示例 `<!-- b:cafebabe -->` 保留。<!-- b:778899aa -->\n\n"
                "### 制作 <!-- b:99aabbcc -->\n\n"
                "- 突出数字。<!-- b:ddeeff00 -->\n\n"
                "> 一手销售台账。<!-- b:00112233 -->\n"
            )

            by_page = planners_dir / "by-page.md"
            by_page.write_text(pure_md, encoding="utf-8")

            fact_check_dir = SKILL_ROOT.parents[1] / "00-system" / "planners-fact-check"
            src_cli = fact_check_dir / "scripts" / "source-index.mjs"
            enum_cli = fact_check_dir / "scripts" / "enumerate-surface.mjs"
            idx_path = planners_dir / "source-index.json"
            surf_path = planners_dir / "surface.json"

            subprocess.run(["node", str(src_cli), "init", str(idx_path), "--source-root", "sources"], check=True, capture_output=True, text=True)
            subprocess.run([
                "node", str(src_cli), "register", str(idx_path),
                "--id", "src-1", "--path", "src.md",
                "--kind", "document", "--role", "主数据源", "--provenance", "primary", "--stamp",
            ], check=True, capture_output=True, text=True)
            idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))

            subprocess.run([
                "node", str(enum_cli), str(by_page),
                "--source-index", str(idx_path), "--out", str(surf_path),
            ], check=True, capture_output=True, text=True)
            surf_doc = json.loads(surf_path.read_text(encoding="utf-8"))
            self.assertEqual(surf_doc["unmatched_in_sources"], [])

            audit_payload = {
                "contract_version": "fact-audit/1.1.0",
                "artifact": {"path": "by-page.md", "sha256": surf_doc["artifact"]["sha256"]},
                "source_index": {"path": "source-index.json", "index_sha256": idx_doc["index_sha256"], "read_at": "2026-12-02"},
                "surface": {
                    "path": "surface.json",
                    "sha256": surf_doc["surface_sha256"],
                    "unmatched_count": 0,
                },
                "checker": "test-clean-hash",
                "checked_at": "2026-12-02",
                "blind_spots": [],
                "suspects": [],
            }
            (planners_dir / "fact-audit.json").write_text(
                json.dumps(audit_payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            # Now overwrite by-page.md with anchored transitional copy (zero prose changes)
            by_page.write_text(anchored_md, encoding="utf-8")
            proj_ok = root / "proj-anchored"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj_ok), "--source", str(by_page)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            pc = json.loads((proj_ok / "_internal/01_content/page_content.json").read_text(encoding="utf-8"))
            p1 = pc["pages"][0]
            self.assertIn("<!-- b:deadbeef -->", p1["content"])
            self.assertIn("<!-- p:in-fence -->", p1["content"])
            self.assertIn("`<!-- b:cafebabe -->`", p1["content"])
            self.assertNotIn("<!-- b:d4e5f6 -->", p1["content"])
            self.assertNotIn("<!-- p:p01", p1["title"])

            # Tampering fenced code block anchor must still be caught
            by_page.write_text(anchored_md.replace("<!-- b:deadbeef -->", "<!-- b:feedface -->"), encoding="utf-8")
            bad_fence = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-bad-fence"), "--source", str(by_page)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad_fence.returncode, 0)

            # Tampering prose in anchored file must still be caught
            by_page.write_text(anchored_md.replace("1200 台", "1300 台"), encoding="utf-8")
            bad_prose = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-bad-prose"), "--source", str(by_page)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad_prose.returncode, 0)

    def test_fenced_code_blocks_preserve_headings_and_quotes_without_splitting_pages(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            by_page = root / "by-page.md"
            by_page.write_text(
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: FenceTest\n---\n\n"
                "# 一、架构与代码\n\n"
                "## 用脚本自动化构建\n\n"
                "### 正文\n\n"
                "自动化流程如下：\n\n"
                "```bash\n"
                "# Step 1: prepare\n"
                "## Demo target\n"
                "### Sub-step\n"
                "echo \"done\"\n"
                "```\n\n"
                "### 口播\n\n"
                "展示完整命令。\n\n"
                "### 制作\n\n"
                "~~~~markdown\n"
                "```\n"
                "# Hijack Attempt\n"
                "## Fake Slide\n"
                "### Fake Section\n"
                "> Fake quote inside fence\n"
                "```\n"
                "~~~~\n\n"
                "> 内部工程手册 P3。\n\n"
                "# 二、收益\n\n"
                "## 耗时下降六成\n\n"
                "### 正文\n\n"
                "单进程完成校验。\n\n"
                "### 制作\n\n"
                "```text\n"
                "> code-fence-quote-at-end\n"
                "```\n",
                encoding="utf-8",
            )

            proj = root / "proj-fence"
            res = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(proj), "--source", str(by_page)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            pc = json.loads((proj / "_internal/01_content/page_content.json").read_text(encoding="utf-8"))
            self.assertEqual(len(pc["pages"]), 2)

            p1, p2 = pc["pages"]
            self.assertEqual(p1["chapter"], "一、架构与代码")
            self.assertEqual(p1["title"], "用脚本自动化构建")
            self.assertIn("# Step 1: prepare", p1["content"])
            self.assertIn("## Demo target", p1["content"])
            self.assertIn("### Sub-step", p1["content"])
            self.assertIn('echo "done"', p1["content"])
            self.assertIn("# Hijack Attempt", p1["production_notes"])
            self.assertIn("## Fake Slide", p1["production_notes"])
            self.assertIn("### Fake Section", p1["production_notes"])
            self.assertIn("> Fake quote inside fence", p1["production_notes"])
            self.assertEqual(p1["sources"], "> 内部工程手册 P3。")

            self.assertEqual(p2["chapter"], "二、收益")
            self.assertEqual(p2["title"], "耗时下降六成")
            self.assertIn("> code-fence-quote-at-end", p2["production_notes"])
            self.assertEqual(p2["sources"], "")

    def test_stray_lead_in_and_non_triad_section_emit_clear_warnings_without_breaking_valid_pages(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)

            # 1) Clean valid page (including #### subheading inside ### 正文) emits no parse warnings
            clean_doc = root / "clean.md"
            clean_doc.write_text(
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: CleanWarn\n---\n\n"
                "# 一、结论\n\n"
                "## 复购提升\n\n"
                "### 正文\n\n"
                "#### 关键发现\n\n"
                "复购率提升至 65%。\n\n"
                "> 调研报告。\n",
                encoding="utf-8",
            )
            res_clean = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-clean"), "--source", str(clean_doc)],
                capture_output=True, text=True,
            )
            self.assertEqual(res_clean.returncode, 0, res_clean.stderr)
            self.assertNotIn("WARNING", res_clean.stderr)

            # 2) Stray lead-in paragraph before ### 正文 and non-triad ### section emit explicit warnings
            warn_doc = root / "warn.md"
            warn_doc.write_text(
                "---\ncontract: planners-doc/2\ndoc: by-page\nproject: WarnDiag\n---\n\n"
                "# 一、结论\n\n"
                "## 复购提升\n\n"
                "导语：这是一段写在正文节之前的游离段落。\n\n"
                "### 正文\n\n"
                "复购率提升至 65%。\n\n"
                "### 补充备注\n\n"
                "这段非三段小节内容不应被静默吞掉。\n\n"
                "> 调研报告。\n",
                encoding="utf-8",
            )
            res_warn = subprocess.run(
                [sys.executable, str(INIT_SCRIPT), str(root / "proj-warn"), "--source", str(warn_doc)],
                capture_output=True, text=True,
            )
            self.assertEqual(res_warn.returncode, 0, res_warn.stderr)
            self.assertIn("WARNING", res_warn.stderr)
            self.assertIn("导语：这是一段写在正文节之前的游离段落", res_warn.stderr)
            self.assertIn("补充备注", res_warn.stderr)

            pc = json.loads((root / "proj-warn/_internal/01_content/page_content.json").read_text(encoding="utf-8"))
            self.assertEqual(pc["pages"][0]["content"], "复购率提升至 65%。")
            self.assertEqual(pc["pages"][0]["sources"], "> 调研报告。")


if __name__ == "__main__":
    unittest.main()
