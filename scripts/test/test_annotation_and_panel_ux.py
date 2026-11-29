"""Browser regression tests for Ticket #07: Annotation UX, panel de-clutter, history banner, and dual-host parity."""
import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / 'test'))

import review_surface  # noqa: E402
import test_workbench_ui as harness  # noqa: E402
from generate_review_html import generate  # noqa: E402
from lib.planners_modules import resolve_module  # noqa: E402
from project_state import PNG, SVG  # noqa: E402
from workbench_store import commit, ensure, get_page  # noqa: E402

sys.path.insert(0, str(resolve_module('planners-review-core') / 'scripts' / 'lib'))
import review_host  # noqa: E402


@unittest.skipUnless(os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1',
                     'set PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright')
class AnnotationModeAndUXTests(harness.WorkbenchBrowserTests):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(5000)
        self.uploaded = {}
        self.page.evaluate("""() => {
          review.upload = async (file, rel) => {
            const buf = new Uint8Array(await file.arrayBuffer());
            const digest = await crypto.subtle.digest('SHA-256', buf);
            const hex = [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
            return { sha256: hex, rel };
          };
        }""")

    def _drag_norm(self, x1, y1, x2, y2):
        box = self.page.locator('#preview').bounding_box()
        self.page.mouse.move(box['x'] + box['width'] * x1, box['y'] + box['height'] * y1)
        self.page.mouse.down()
        self.page.mouse.move(box['x'] + box['width'] * x2, box['y'] + box['height'] * y2, steps=5)
        self.page.mouse.up()

    def test_annotation_mode_is_sticky_with_M_and_exits_on_Esc_or_select(self):
        mark_btn = self.page.locator('#mark')
        self.assertEqual(mark_btn.inner_text().strip(), '批注')
        self.page.keyboard.press('m')
        self.assertTrue(self.page.evaluate('() => marking === true'))
        self.assertEqual(mark_btn.get_attribute('aria-pressed'), 'true')

        # Box 1 -> submit -> stays in sticky Annotation mode
        self._drag_norm(0.05, 0.12, 0.35, 0.28)
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.page.locator('#regionNote').fill('第一处批注')
        self.page.locator('#regionSaveBtn').click()
        self.assertTrue(self.page.locator('#regionDialog').is_hidden())
        self.assertTrue(self.page.evaluate('() => marking === true'),
                        'Submitting an annotation must keep Annotation mode active')
        self.assertEqual(mark_btn.get_attribute('aria-pressed'), 'true')

        # Box 2 immediately without re-clicking #mark
        self._drag_norm(0.05, 0.35, 0.35, 0.50)
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.page.locator('#regionNote').fill('第二处批注')
        self.page.locator('#regionSaveBtn').click()
        self.assertEqual(self.page.locator('#regionOverlay .canvas-region-box').count(), 2)
        self.assertTrue(self.page.evaluate('() => marking === true'))

        # Esc exits Annotation mode back to Selection
        self.page.keyboard.press('Escape')
        self.assertTrue(self.page.evaluate('() => marking === false'))
        self.assertEqual(self.page.locator('#modeSelect').get_attribute('aria-pressed'), 'true')
        self.assertEqual(mark_btn.get_attribute('aria-pressed'), 'false')

        # Re-enter via #mark and exit via #modeSelect
        mark_btn.click()
        self.assertTrue(self.page.evaluate('() => marking === true'))
        self.page.locator('#modeSelect').click()
        self.assertTrue(self.page.evaluate('() => marking === false'))
        self.assertEqual(self.errors, [])

    def test_line_polyline_hittest_chips_and_multitarget_rewrite(self):
        # Load an SVG containing <rect>, <line>, <polyline>, and multiple <text> elements
        svg_markup = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#FFFFFF"/>'
            '<rect id="card" x="100" y="100" width="700" height="360" fill="#F3F4F6"/>'
            '<text id="t1" x="140" y="180" font-size="40" fill="#111111">主标题文本</text>'
            '<text id="t2" x="140" y="250" font-size="28" fill="#333333">副标题文本</text>'
            '<line id="sep" x1="140" y1="300" x2="720" y2="300" stroke="#111111" stroke-width="4"/>'
            '<polyline id="trend" points="140,400 320,350 520,380 700,320" fill="none" stroke="#E24B2B" stroke-width="4"/>'
            '</svg>'
        )
        cand = self.root / 'multi_hit.svg'
        cand.write_text(svg_markup, encoding='utf-8')
        rev = get_page(self.root, 'alpha')['revision']
        res = commit(self.root, {'op': 'save', 'operation_id': 'hit_svg', 'page_key': 'alpha',
                                 'base_revision': rev, 'author': 'model', 'candidate': str(cand)})
        self.assertTrue(res['ok'], res)
        self.page.evaluate('() => onHostChanged(true)')
        self.page.wait_for_function("document.querySelector('#svgStageWrap text')?.textContent === '主标题文本'")

        self.page.keyboard.press('m')
        # Drag over card + t1 + t2 + sep line + trend polyline
        self._drag_norm(0.06, 0.10, 0.40, 0.40)
        self.page.wait_for_selector('#regionDialog:not([hidden])')

        chips = self.page.locator('#regionHitInfo .region-hit-chip')
        self.assertGreaterEqual(chips.count(), 4)
        hit_text = self.page.locator('#regionHitInfo').inner_text()
        self.assertIn('主标题文本', hit_text)
        self.assertIn('副标题文本', hit_text)
        self.assertIn('线条', hit_text)
        self.assertNotRegex(hit_text, r'\bwb_[A-Za-z0-9_-]+\b')

        # Multi-target hit set containing <text> must still show rewrite checkbox and list text targets
        rewrite_label = self.page.locator('#regionRewriteLabel')
        self.assertTrue(rewrite_label.is_visible())
        self.assertIn('主标题文本', rewrite_label.inner_text())
        self.assertIn('副标题文本', rewrite_label.inner_text())

        self.page.locator('#allowRewrite').check()
        self.page.locator('#regionNote').fill('调整标题与线条对齐')
        self.page.locator('#regionSaveBtn').click()

        rewrite_els = self.page.evaluate('() => state.alpha.rewrite_elements')
        self.assertIn('t1', rewrite_els)
        self.assertIn('t2', rewrite_els)
        self.assertEqual(self.errors, [])

    def test_clickable_pin_edit_delete_and_hover_caption_flip(self):
        self.page.keyboard.press('m')
        # Draw box near top edge of canvas (y=0.01..0.10) to trigger downward caption flip
        self._drag_norm(0.10, 0.01, 0.35, 0.10)
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.page.locator('#regionNote').fill('顶部区域意见')
        self.page.locator('#regionSaveBtn').click()

        # Caption should be hidden until hover
        cap = self.page.locator('#regionOverlay .canvas-region-caption').first
        self.assertFalse(cap.is_visible(), 'Caption must be hover-only, hidden by default')

        # Hover pin -> caption appears and flips downward inside preview bounds
        badge = self.page.locator('#regionOverlay .canvas-region-badge').first
        badge.hover()
        self.assertTrue(cap.is_visible(), 'Caption must show on badge hover')
        preview_box = self.page.locator('#preview').bounding_box()
        cap_box = cap.bounding_box()
        badge_box = badge.bounding_box()
        self.assertGreaterEqual(cap_box['y'], preview_box['y'] - 1,
                                'Top-edge caption must flip downward so it is not clipped')
        self.assertGreaterEqual(cap_box['y'], badge_box['y'],
                                'Flipped caption should appear below the badge')

        # Hover list item -> caption also shows
        self.page.mouse.move(10, 10)
        self.assertFalse(cap.is_visible())
        self.page.locator('#regions .annotation').first.hover()
        self.assertTrue(cap.is_visible())

        # Click pin ① directly -> opens #regionDialog in edit/delete mode
        badge.click()
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.assertEqual(self.page.locator('#regionNote').input_value(), '顶部区域意见')
        self.assertTrue(self.page.locator('#regionDeleteBtn').is_visible())

        # Modify text & save in place
        self.page.locator('#regionNote').fill('已更新的顶部批注')
        self.page.locator('#regionSaveBtn').click()
        self.assertEqual(self.page.locator('#regionOverlay .canvas-region-box').count(), 1)
        self.assertIn('已更新的顶部批注', self.page.locator('#regions .annotation').first.inner_text())

        # Click pin ① again and delete
        badge.click()
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.page.locator('#regionDeleteBtn').click()
        self.assertEqual(self.page.locator('#regionOverlay .canvas-region-box').count(), 0)
        self.assertEqual(self.page.locator('#regions .annotation').count(), 0)
        self.assertEqual(self.errors, [])

    def test_two_tier_topbar_header_slide_title_and_rail_tooltips(self):
        # Two-tier topbar exists: <header> + .ppt-toolbar
        self.assertTrue(self.page.locator('header').is_visible())
        self.assertTrue(self.page.locator('.ppt-toolbar').is_visible())

        header_title = self.page.locator('header #headerSlideTitle')
        self.assertTrue(header_title.is_visible())
        self.assertIn('1 / 2', header_title.inner_text())
        self.assertIn('alpha', header_title.inner_text())

        # Rail buttons show real slide title in title tooltip
        rail_titles = self.page.evaluate(
            "() => [...document.querySelectorAll('#rail button')].map(b => b.title)"
        )
        self.assertEqual(rail_titles, ['alpha', 'omega'])

        # Navigating updates header slide title
        self.page.locator('#pageNext').click()
        self.page.wait_for_function("page().key === 'omega'")
        self.assertIn('2 / 2', header_title.inner_text())
        self.assertIn('omega', header_title.inner_text())
        self.assertEqual(self.errors, [])

    def test_right_panel_decluttered_with_paperclip_chips_and_separated_notes(self):
        # Legacy 18-control #assets wall & green #svgEditsPanel must be gone
        self.assertEqual(self.page.locator('#svgEditsPanel').count(), 0)
        self.assertEqual(self.page.locator('#assets .seg').count(), 0)
        self.assertEqual(self.page.locator('#assets .grid9').count(), 0)
        self.assertEqual(self.page.locator('#addDrop').count(), 0)

        # Edit an element on canvas -> must not resurrect any #svgEditsPanel
        self.edit('Canvas direct edit')
        self.assertEqual(self.page.locator('#svgEditsPanel').count(), 0)

        # Compact paperclip attach button exists beside #feedback
        attach_btn = self.page.locator('#attachRefBtn')
        self.assertTrue(attach_btn.is_visible())
        self.assertEqual(attach_btn.locator('[data-review-icon="Paperclip"]').count(), 1)

        # Upload image via #newFile (or drop/paste), renders compact chip with filename + × remove
        img_path = self.root / SVG / 'photo.png'
        self.page.locator('#newFile').set_input_files(str(img_path))
        chip = self.page.locator('#refAttachments .ref-chip')
        self.page.wait_for_selector('#refAttachments .ref-chip')
        self.assertEqual(chip.count(), 1)
        self.assertIn('photo.png', chip.first.inner_text())
        self.assertTrue(chip.first.locator('img').is_visible())

        # Verify state[key].assets schema matches contract
        asset_entry = self.page.evaluate("() => state.alpha.assets[0]")
        self.assertEqual(asset_entry['operation'], 'add')
        self.assertEqual(asset_entry['fit'], 'contain')
        self.assertEqual(asset_entry['ratio'], 'original')
        self.assertEqual(asset_entry['anchor'], 'center')
        self.assertTrue(asset_entry['path'].startswith('_internal/05_review/uploads/alpha/'))
        self.assertTrue(asset_entry['sha256'])

        # Remove chip via × button
        chip.first.locator('.ref-chip-remove').click()
        self.assertEqual(self.page.locator('#refAttachments .ref-chip').count(), 0)
        self.assertEqual(self.page.evaluate("() => state.alpha.assets.length"), 0)

        # Paste an image into #feedback also attaches a chip
        self.page.evaluate("""() => {
          const dt = new DataTransfer();
          const bytes = new Uint8Array([137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,1,0,0,0,1,8,6,0,0,0,31,21,196,137,0,0,0,10,73,68,65,84,120,156,99,0,1,0,0,5,0,1,13,10,45,180,0,0,0,0,73,69,78,68,174,66,96,130]);
          const file = new File([bytes], 'pasted-ref.png', { type: 'image/png' });
          dt.items.add(file);
          const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
          document.querySelector('#feedback').dispatchEvent(ev);
        }""")
        self.page.wait_for_selector('#refAttachments .ref-chip')
        self.assertIn('pasted-ref.png', self.page.locator('#refAttachments .ref-chip').first.inner_text())

        # Clear separation between LLM feedback group and autosaved #notes group
        feedback_group = self.page.locator('#feedbackGroup')
        notes_group = self.page.locator('#notesGroup')
        self.assertTrue(feedback_group.is_visible())
        self.assertTrue(notes_group.is_visible())
        self.assertIn('自动保存', notes_group.inner_text())
        self.assertEqual(feedback_group.locator('#notes').count(), 0)
        self.assertEqual(notes_group.locator('#feedback').count(), 0)
        self.assertEqual(self.errors, [])

    def test_history_options_readonly_banner_return_restore_and_zero_jargon(self):
        first_rev = get_page(self.root, 'alpha')['revision']
        self.edit('Human edit v2')
        self.assertTrue(self.flush())
        v2_rev = get_page(self.root, 'alpha')['revision']
        # Preserve guarded heading text so model candidate passes Guard check
        cand = self.root / 'ai_v3.svg'
        cand.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#fff"/>'
            '<text id="heading" x="120" y="180" font-size="48">Human edit v2</text>'
            '<text id="ai_note" x="120" y="280" font-size="32">AI v3</text></svg>',
            encoding='utf-8'
        )
        res = commit(self.root, {
            'op': 'save', 'operation_id': 'ai_v3_op', 'page_key': 'alpha',
            'base_revision': v2_rev, 'author': 'model', 'candidate': str(cand)
        })
        self.assertTrue(res['ok'], res)
        self.page.evaluate('() => onHostChanged(true)')
        self.page.wait_for_function("document.querySelectorAll('#svgStageWrap text')[1]?.textContent === 'AI v3'")

        # Open version menu -> check localized MM/DD HH:mm · 自动保存 / AI 生成 / 导入 options
        self.page.locator('#versionMenu summary').click()
        labels = self.page.locator('#historyRevision option').all_inner_texts()
        self.assertEqual(labels[0], '当前版本')
        self.assertRegex(labels[1], r'^\d{2}/\d{2} \d{2}:\d{2} · 自动保存$')
        self.assertRegex(labels[2], r'^\d{2}/\d{2} \d{2}:\d{2} · 导入$')

        # Switch to historical revision -> read-only banner appears above stage with 返回当前 & 恢复此版
        self.assertTrue(self.page.locator('#historyReadonlyBanner').is_hidden())
        self.page.locator('#historyRevision').select_option(first_rev)
        self.page.wait_for_function("previous && document.querySelector('#svgStageWrap text')?.textContent === 'Original'")
        banner = self.page.locator('#historyReadonlyBanner')
        self.assertTrue(banner.is_visible())
        banner_box = banner.bounding_box()
        preview_box = self.page.locator('#preview').bounding_box()
        self.assertLessEqual(banner_box['y'] + banner_box['height'], preview_box['y'] + 2)
        self.assertTrue(banner.get_by_text('返回当前', exact=True).is_visible())
        self.assertTrue(banner.get_by_text('恢复此版', exact=True).is_visible())

        # Click 返回当前 -> returns to latest and hides banner
        banner.get_by_text('返回当前', exact=True).click()
        self.page.wait_for_function("!previous && document.querySelectorAll('#svgStageWrap text')[1]?.textContent === 'AI v3'")
        self.assertTrue(banner.is_hidden())

        # Preview again and click 恢复此版 -> opens restore dialog and restores
        self.page.locator('#historyRevision').select_option(first_rev)
        self.page.wait_for_function("previous")
        self.assertTrue(banner.is_visible())
        banner.get_by_text('恢复此版', exact=True).click()
        self.page.locator('#restoreDialog').get_by_text('恢复', exact=True).click()
        self.page.wait_for_function("!previous && document.querySelector('#svgStageWrap text')?.textContent === 'Original'")
        self.assertTrue(banner.is_hidden())

        # Check visible text across UI & layout gallery has zero engineering jargon
        self.page.locator('#pageLayoutBtn').click()
        self.page.wait_for_selector('#layoutGalleryPanel:not([hidden])')
        visible_text = self.page.locator('body').inner_text()
        self.assertNotIn('wb_', visible_text)
        self.assertNotIn('fidelity', visible_text.lower())
        self.assertNotIn('p01_cover', visible_text)
        self.assertNotIn('postMessage', visible_text)
        self.assertNotIn('变化戳', visible_text)
        self.assertEqual(self.errors, [])

    def test_dsh_export_collapses_cli_details_while_http_expands_it(self):
        # DSH postMessage wake succeeds -> exportCommandDetails is collapsed (open == False)
        self.assertTrue(self.page.evaluate('() => exportWorkbench()'))
        self.page.wait_for_selector('#exportDialog[open]')
        self.assertFalse(self.page.evaluate("() => document.querySelector('#exportCommandDetails').open"),
                         'DSH postMessage wake success should collapse export CLI details')
        self.page.locator('#exportDialog').get_by_text('返回', exact=True).click()

        # HTTP transport -> exportCommandDetails is expanded (open == True)
        self.page.evaluate("() => { review.transport = 'http'; }")
        self.assertTrue(self.page.evaluate('() => exportWorkbench()'))
        self.page.wait_for_selector('#exportDialog[open]')
        self.assertTrue(self.page.evaluate("() => document.querySelector('#exportCommandDetails').open"),
                        'HTTP host should expand export CLI details')
        self.assertEqual(self.errors, [])

    def test_dual_host_page_dispatch_parity_http_and_dsh_sidebar(self):
        # 1) Real local HTTP host: #pageDispatch is visible and commits a page-scoped task
        with patch.dict(os.environ, {'PLANNERS_REVIEW_PYTHON': sys.executable}):
            host = review_host.start_host(self.root / review_surface.SURFACE_REL)
        try:
            http_page = self.browser.new_page(viewport={'width': 1440, 'height': 950})
            http_errors = []
            http_page.on('pageerror', lambda err: http_errors.append(str(err)))
            http_page.goto(host['url'])
            http_page.wait_for_function("typeof canCommand!=='undefined' && canCommand && workbenchReady")
            self.assertTrue(http_page.locator('#pageDispatch').is_visible(),
                            '#pageDispatch must be visible on local HTTP host when canCommand is true')
            http_page.locator('#feedback').fill('Local HTTP single-page feedback')
            http_page.locator('#pageDispatch').click()
            http_page.wait_for_function("state.alpha.task !== null")
            tasks = ensure(self.root)['tasks']
            latest = list(tasks.values())[-1]
            self.assertEqual(latest['scope'], 'page')
            self.assertEqual(list(latest['pages']), ['alpha'])
            self.assertEqual(latest['pages']['alpha']['feedback'], 'Local HTTP single-page feedback')
            self.assertIn('回到对话', http_page.locator('#message').inner_text())
            self.assertEqual(http_errors, [])
            http_page.close()
        finally:
            review_host.stop_host(host)

        # 2) Simulated DSH postMessage iframe: #pageDispatch is visible and commits + wakes
        self.assertTrue(self.page.locator('#pageDispatch').is_visible())
        self.page.locator('#feedback').fill('DSH sidebar single-page feedback')
        before_tasks = set(ensure(self.root)['tasks'])
        self.page.locator('#pageDispatch').click()
        self.page.wait_for_function(
            "() => Object.values(feedbackTasks).some(t => t.pages?.alpha?.feedback === 'DSH sidebar single-page feedback')"
        )
        self.page.wait_for_function("() => (window.__wakeCount || 0) > 0")
        created = [t for tid, t in ensure(self.root)['tasks'].items() if tid not in before_tasks]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]['scope'], 'page')
        self.assertEqual(created[0]['pages']['alpha']['feedback'], 'DSH sidebar single-page feedback')
        self.assertTrue(any(w.get('unit') == 'alpha' for w in self.wakes))

        # 3) When canCommand is false, #pageDispatch is hidden
        self.page.evaluate("() => commandUnsupported('test')")
        self.assertFalse(self.page.locator('#pageDispatch').is_visible())
        self.assertEqual(self.errors, [])


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for name in sorted(AnnotationModeAndUXTests.__dict__):
        if name.startswith('test_'):
            suite.addTest(AnnotationModeAndUXTests(name))
    return suite


if __name__ == '__main__':
    unittest.main()
