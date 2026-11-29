#!/usr/bin/env python3
"""单一 PPT 路线的布局与样式校验规则回归（含文字出画布、内联样式与禁止特性）。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from canvas_frame import FRAME_H_INT, FRAME_VIEWBOX, FRAME_W_INT  # noqa: E402
from validate_svg_layout import validate_file  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]
HEAD = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{FRAME_W_INT}" height="{FRAME_H_INT}" '
        f'viewBox="{FRAME_VIEWBOX}">')
TITLE = "所有人都穿上理由就没了"


class RouteRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.svg = self.root / "page.svg"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, body):
        self.svg.write_text(HEAD + body + "</svg>", encoding="utf-8")
        return self.svg

    @staticmethod
    def codes(report):
        return [issue["code"] for issue in report["issues"]]

    # ---- A1 文字出画布 ----
    def test_text_outside_canvas_is_an_error(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   f'<text x="1700" y="300" font-size="72" font-family="Arial" fill="#111111">{TITLE}</text>')
        report = validate_file(self.svg)
        self.assertIn("TEXT_OUTSIDE_CANVAS", self.codes(report))
        self.assertEqual(report["summary"]["errors"], 1)
        self.assertEqual(report["status"], "fail")
        issue = next(i for i in report["issues"] if i["code"] == "TEXT_OUTSIDE_CANVAS")
        self.assertEqual(issue["severity"], "error")
        self.assertGreater(issue["detail"]["x"] + issue["detail"]["w"], FRAME_W_INT + 5)
        self.assertEqual([i["severity"] for i in report["issues"] if i["code"] == "OUTSIDE_SAFE_MARGIN"],
                         ["info"])

    def test_text_inside_canvas_is_not_flagged(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   f'<text x="180" y="300" font-size="72" font-family="Arial" fill="#111111">{TITLE}</text>')
        report = validate_file(self.svg)
        self.assertNotIn("TEXT_OUTSIDE_CANVAS", self.codes(report))
        self.assertEqual(report["summary"]["errors"], 0)

    def test_centered_text_is_measured_from_its_anchor(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   f'<text x="960" y="300" font-size="72" font-family="Arial" fill="#111111" '
                   f'text-anchor="middle">{TITLE}</text>')
        self.assertNotIn("TEXT_OUTSIDE_CANVAS", self.codes(validate_file(self.svg)))

    def test_self_check_still_catches_text_outside_canvas(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   f'<text x="1700" y="300" font-size="72" font-family="Arial" fill="#111111">{TITLE}</text>')
        self.assertIn("TEXT_OUTSIDE_CANVAS", self.codes(validate_file(self.svg, quick_mode=True)))

    # ---- N-1：风格 token 经内联 <style> 落地 ----

    THEMED = ('<style>'
              ':root { --text: #0a0a0a; --font-body: "Inter", sans-serif; --accent: #2541ee; }'
              '.title, .subtitle { fill: var(--text); font-family: var(--font-body); }'
              '.hero { font-weight: 900; }'
              '</style>'
              '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
              '<text id="headline" class="title hero" x="180" y="240" font-size="48">标题</text>'
              '<text id="sub" class="subtitle" x="180" y="320" font-size="24">副标题</text>')

    def test_class_rule_inside_the_page_stylesheet_satisfies_the_text_requirement(self):
        self.write(self.THEMED)
        report = validate_file(self.svg)
        self.assertEqual(self.codes(report), [])
        self.assertEqual(report["status"], "pass")

    def test_style_attribute_with_a_defined_token_satisfies_it(self):
        self.write('<style>:root { --accent: #2541ee; --font-body: Inter; }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" x="180" y="240" font-size="48" '
                   'style="fill: var(--accent); font-family: var(--font-body)">行内</text>')
        report = validate_file(self.svg)
        self.assertEqual(self.codes(report), [])
        self.assertEqual(report["status"], "pass")

    def test_a_descendant_class_selector_also_counts(self):
        self.write('<style>:root { --text: #0a0a0a; --font-body: Inter; }'
                   '.card .title { fill: var(--text); font-family: var(--font-body); }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<g class="card"><text id="t" class="title" x="180" y="240" font-size="48">标题</text></g>')
        self.assertEqual(self.codes(validate_file(self.svg)), [])

    def test_undefined_token_is_a_hard_error(self):
        self.write('<style>:root { --text: #0a0a0a; }'
                   '.title { fill: var(--text); font-family: var(--font-body); }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="headline" class="title" x="180" y="240" font-size="48">标题</text>')
        report = validate_file(self.svg)
        self.assertIn("UNDEFINED_CSS_VAR", self.codes(report))
        issue = next(i for i in report["issues"] if i["code"] == "UNDEFINED_CSS_VAR")
        self.assertEqual(issue["severity"], "error")
        self.assertIn("--font-body", issue["message"])
        self.assertIn("font-family", issue["message"])
        self.assertEqual(issue["target"], "text_1")
        self.assertIn(":root", issue["hint"])
        self.assertIn("没有回退值", issue["detail"])
        self.assertIn("取不到颜色", issue["detail"])

    def test_a_fallback_value_still_errors_and_says_what_it_costs(self):
        self.write('<style>:root { --text: #0a0a0a; }'
                   '.caption { fill: var(--accent-typo, #ff0000); '
                   'font-family: var(--font-body, Inter); }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" class="caption" x="180" y="240" font-size="48">花字</text>')
        report = validate_file(self.svg)
        issues = [i for i in report["issues"] if i["code"] == "UNDEFINED_CSS_VAR"]
        self.assertEqual(len(issues), 2)
        self.assertTrue(all(i["severity"] == "error" for i in issues))
        detail = issues[0]["detail"]
        self.assertIn("--accent-typo", detail)
        self.assertIn("#ff0000", detail)
        self.assertIn("看起来正常", detail)
        self.assertIn("换模板或风格文档时这一处不会跟着变", detail)
        self.assertIn("class 命中的 <style> 规则", detail)

    def test_undefined_token_in_an_element_attribute_is_caught_too(self):
        self.write('<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" x="180" y="240" font-size="48" fill="var(--nope)" '
                   'font-family="Inter">标题</text>')
        report = validate_file(self.svg)
        codes = self.codes(report)
        self.assertIn("UNDEFINED_CSS_VAR", codes)
        self.assertNotIn("MISSING_FILL", codes)

    def test_a_stylesheet_rule_that_matches_no_class_does_not_pass_the_text(self):
        self.write('<style>:root { --text: #0a0a0a; }'
                   '.somewhere-else { fill: var(--text); font-family: Inter; }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" class="headline" x="180" y="240" font-size="48">标题</text>')
        report = validate_file(self.svg)
        self.assertIn("MISSING_FILL", self.codes(report))
        self.assertIn("MISSING_FONT_FAMILY", self.codes(report))

    def test_an_element_selector_is_not_treated_as_a_class_match(self):
        self.write('<style>:root { --text: #0a0a0a; }'
                   'text { fill: var(--text); font-family: Inter; }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" x="180" y="240" font-size="48">标题</text>')
        self.assertIn("MISSING_FILL", self.codes(validate_file(self.svg)))

    def test_a_stylesheet_inside_a_comment_does_not_count(self):
        self.write('<!-- <style>.title { fill: #000; font-family: Inter; }</style> -->'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" class="title" x="180" y="240" font-size="48">标题</text>')
        self.assertIn("MISSING_FILL", self.codes(validate_file(self.svg)))

    def test_invalid_font_weight_from_the_stylesheet_is_still_an_error(self):
        self.write('<style>:root { --text: #0a0a0a; --font-body: Inter; }'
                   '.title { fill: var(--text); font-family: var(--font-body); font-weight: heavy; }</style>'
                   '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<text id="t" class="title" x="180" y="240" font-size="48">标题</text>')
        self.assertIn("INVALID_FONT_WEIGHT", self.codes(validate_file(self.svg)))

    def test_slides_route_resolves_stylesheet_and_css_vars(self):
        self.write(self.THEMED)
        report = validate_file(self.svg)
        codes = self.codes(report)
        self.assertNotIn("MISSING_FILL", codes)
        self.assertNotIn("MISSING_FONT_FAMILY", codes)
        self.assertNotIn("PROHIBITED_STYLE", codes)
        self.assertNotIn("UNDEFINED_CSS_VAR", codes)

    # ---- 单一 PPT 路线检查 ----

    def demo_invalid_ppt_page(self):
        return self.write('<style>.k { font-weight: 700; }</style>'
                          '<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                          '<text id="caption-1" class="k" x="180" y="300" font-size="10" '
                          'font-family="Arial" fill="#111111">小字</text>'
                          '<animate id="pulse" attributeName="opacity" dur="1s"/>'
                          '<line id="rule-1" x1="0" y1="0" x2="10" y2="10" transform="rotate(3)"/>')

    def test_single_route_runs_all_ppt_checks(self):
        self.demo_invalid_ppt_page()
        report = validate_file(self.svg)
        codes = self.codes(report)
        for code in ("PROHIBITED_ANIMATE", "PROHIBITED_TRANSFORM",
                     "TEXT_BELOW_READABILITY_FLOOR"):
            self.assertIn(code, codes)

    def test_skew_and_matrix_are_prohibited_transforms(self):
        self.write('<rect id="stage" width="1920" height="1080" fill="#ffffff"/>'
                   '<g transform="matrix(1 0 0 1 10 10)"><rect width="10" height="10" fill="#111111"/></g>')
        self.assertIn("PROHIBITED_TRANSFORM", self.codes(validate_file(self.svg)))

    def test_tspan_linebreak_supported(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   '<text x="180" y="300" font-size="48" font-family="Arial" fill="#111111">'
                   '<tspan x="180" dy="0">甲</tspan><tspan x="180" dy="56">乙</tspan></text>')
        self.assertNotIn("TSPAN_LINEBREAK", self.codes(validate_file(self.svg)))

    def test_overlap_and_missing_fill_are_detected(self):
        self.write('<rect width="1920" height="1080" fill="#ffffff"/>'
                   '<text x="100" y="200" font-size="48" font-family="Arial" fill="#111111">A</text>'
                   '<text x="110" y="205" font-size="48" font-family="Arial">B</text>')
        codes = self.codes(validate_file(self.svg))
        self.assertIn("MISSING_FILL", codes)
        self.assertIn("TEXT_OVERLAP", codes)

    def test_stretched_image_is_refused(self):
        (self.root / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        self.write('<image href="pic.png" x="0" y="0" width="100" height="100" preserveAspectRatio="none"/>')
        self.assertIn("IMAGE_ASPECT_DISTORTION", self.codes(validate_file(self.svg)))

    def test_cli_rejects_retired_route_and_fidelity_flags(self):
        self.demo_invalid_ppt_page()
        for retired_flag in (("--route", "video"), ("--fidelity-template", str(self.root / "nope.json"))):
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "validate_svg_layout.py"), str(self.svg.parent),
                 "--file", str(self.svg), *retired_flag], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)

    def test_cli_runs_single_route_checks(self):
        self.demo_invalid_ppt_page()
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "validate_svg_layout.py"), str(self.svg.parent),
             "--file", str(self.svg)], capture_output=True, text=True)
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertGreater(payload["summary"]["errors"], 0)


if __name__ == "__main__":
    unittest.main()
