"""Regression tests for Ticket #05: modular workbench builder, route isolation, and 6 engine bug fixes."""
import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
ASSETS = SCRIPTS.parent / 'assets' / 'review'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / 'test'))

import test_workbench_ui as harness  # noqa: E402
from generate_review_html import generate, template_fingerprint  # noqa: E402
from generate_template_review_html import assemble_review_html, generate_pack_review  # noqa: E402
from generate_template_select_html import generate as generate_template_select  # noqa: E402
from lib.planners_modules import resolve_module  # noqa: E402
from project_state import CONTENT, PROJECT, SVG, read, write  # noqa: E402
from workbench_store import commit, ensure, get_page  # noqa: E402
import review_surface  # noqa: E402
sys.path.insert(0, str(resolve_module('planners-review-core') / 'scripts' / 'lib'))
import review_host  # noqa: E402


class ModularBuilderUnitTests(unittest.TestCase):
    def test_builder_exists_and_legacy_monolith_removed(self):
        from lib import review_html_builder  # noqa: F401
        self.assertFalse((ASSETS / 'review.html').exists(), 'Legacy review.html monolith must be removed')
        self.assertFalse((ASSETS / 'workbench-tools.js').exists(), 'Legacy workbench-tools.js must be removed')
        self.assertTrue((ASSETS / 'shell.html').is_file())
        self.assertTrue((ASSETS / 'ui-base.css').is_file())
        self.assertTrue((ASSETS / 'workbench.css').is_file())
        self.assertTrue((ASSETS / 'icons.js').is_file())
        self.assertTrue((ASSETS / 'logics-mark.svg').is_file())

    def test_template_fingerprint_hashes_all_modular_sources(self):
        fp1 = template_fingerprint()
        self.assertTrue(fp1)
        # Every participating file under assets/review/ plus builder must contribute to the fingerprint.
        target = ASSETS / 'js' / 'core' / 'rail.js'
        original = target.read_text(encoding='utf-8')
        try:
            target.write_text(original + '\n/* fp probe */\n', encoding='utf-8')
            fp2 = template_fingerprint()
            self.assertNotEqual(fp1, fp2, 'template_fingerprint must reflect edits to modular JS files')
        finally:
            target.write_text(original, encoding='utf-8')

    def test_route_isolation_for_template_and_select(self):
        tpl_html = assemble_review_html({'project': 'T', 'route': 'template', 'order': [], 'pages': []})
        sel_html = assemble_review_html({'project': 'S', 'route': 'template-select', 'order': [], 'pages': []})
        for html in (tpl_html, sel_html):
            self.assertNotIn('function syncFromHost', html, 'Template routes must not bundle slides store sync')
            self.assertNotIn('function updateFindMatches', html, 'Template routes must not bundle find/replace')
            self.assertNotIn('function stepFontSize', html, 'Template routes must not bundle element-level direct edit')
            self.assertEqual(html.count('{{REVIEW_BRIDGE}}'), 1)
            self.assertIn('\n{{REVIEW_BRIDGE}}\n', html)

    def test_slides_build_contains_required_icons_and_drops_dead_code(self):
        html = assemble_review_html({'project': 'P', 'route': 'slides', 'order': [], 'pages': [], 'gallery': {'templates': []}})
        for icon in ('Bold', 'Palette', 'Image', 'Maximize2', 'Minimize2', 'Paperclip', 'Redo2'):
            self.assertIn(f'"{icon}"', html, f'Missing self-hosted icon {icon}')
        for zombie in ('id="previewState"', 'id="previousNote"', 'id="stageModeHint"',
                       'id="elHighlightTag"', 'id="rewriteScope"', 'id="inlineTextInput"'):
            self.assertNotIn(zombie, html, f'Zombie DOM {zombie} must be removed')
        for dead_fn in ('function clearRegions(', 'function readSnapshot(', 'function refreshStale(',
                        'function swapImages(', 'function cleanSvgEditsForExport(', 'function collect(',
                        'function wakeNote(', 'function push('):
            self.assertNotIn(dead_fn, html, f'Dead function {dead_fn} must be removed')
        self.assertNotIn('setInterval(', html.split('const data=', 1)[1],
                         '3500ms blind setInterval polling must be removed from slides JS')

    def test_single_pass_placeholder_and_case_insensitive_script_escape(self):
        from lib import review_html_builder as rhb
        self.assertNotIn('</SCRIPT', rhb._safe_inline_script("const s = '</SCRIPT>';"))
        payload = {
            'project': 'Test __SCRIPTS__',
            'route': 'slides',
            'order': ['p1'],
            'pages': [{
                'key': 'p1',
                'title': 'Title __SCRIPTS__ </SCRIPT>',
                'svgMarkup': '<svg xmlns="http://www.w3.org/2000/svg"><text>__SCRIPTS__ </SCRIPT></text></svg>',
            }],
            'gallery': {'templates': []},
        }
        html = rhb.build_review_html('slides', payload)
        data_line = next(line for line in html.splitlines() if line.startswith('const data='))
        self.assertNotIn('function syncFromHost', data_line)
        self.assertNotIn('</SCRIPT>', data_line)
        self.assertIn('Title __SCRIPTS__', data_line)


@unittest.skipUnless(os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1',
                     'set PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright')
class WorkbenchEngineFixesBrowserTests(harness.WorkbenchBrowserTests):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(5000)

    def test_bug1_sync_clears_updated_pages_and_preserves_selection(self):
        """Bug #1: syncFromHost remounts current page once, clears updatedPages, and does not keep wiping selection."""
        current = get_page(self.root, 'alpha')
        identity = next(node.get('data-workbench-id') for node in ET.fromstring(current['svg']).iter()
                        if node.get('id') == 'heading')
        res = commit(self.root, {
            'op': 'save', 'operation_id': 'bug1_ahead', 'page_key': 'alpha',
            'base_revision': current['revision'], 'author': 'human',
            'edits': [{'element_id': identity, 'kind': 'text', 'value': 'Model updated once'}],
        }, browser=True)
        self.assertTrue(res['ok'], res)
        self.page.evaluate('() => onHostChanged(true)')
        self.page.wait_for_function("document.querySelector('#svgStageWrap text')?.textContent === 'Model updated once'")
        self.assertFalse(self.page.evaluate("() => updatedPages.has('alpha')"),
                         'updatedPages must delete current page key immediately after remount')

        # Select an element, then run onHostChanged() again; selection must survive!
        self.page.locator('#svgStageWrap text').first.click()
        selected_before = self.page.evaluate('() => selectedReviewId')
        self.assertIsNotNone(selected_before)
        self.page.evaluate('() => onHostChanged(true)')
        self.page.wait_for_timeout(150)
        self.assertEqual(self.page.evaluate('() => selectedReviewId'), selected_before,
                         'Subsequent sync must not remount current page or wipe selection')

    def test_bug2_no_idle_polling_and_syncs_on_changed_or_focus(self):
        """Bug #2: idle workbench makes zero op:state calls over 4s; syncs on changed event and throttled window focus."""
        self.page.wait_for_timeout(200)
        self.calls.clear()
        self.page.wait_for_timeout(4000)
        idle_states = [c for c in self.calls if c.get('op') == 'state']
        self.assertEqual(idle_states, [], f'Idle workbench must not poll op:state: {idle_states}')

        # Changed event triggers sync
        current = get_page(self.root, 'alpha')
        commit(self.root, {
            'op': 'save', 'operation_id': 'bug2_changed', 'page_key': 'alpha',
            'base_revision': current['revision'], 'author': 'human',
            'edits': [{'element_id': 'heading', 'kind': 'text', 'value': 'Synced via changed'}],
        }, browser=True)
        self.page.evaluate("() => window.__changedCallbacks.forEach(fn => fn({}))")
        self.page.wait_for_function("document.querySelector('#svgStageWrap text')?.textContent === 'Synced via changed'")

        # Throttled focus event triggers sync
        self.calls.clear()
        self.page.evaluate("() => { if (typeof resetFocusSyncThrottle === 'function') resetFocusSyncThrottle(); window.dispatchEvent(new Event('focus')); }")
        self.page.wait_for_function("() => true")
        self.page.wait_for_timeout(200)
        self.assertTrue(any(c.get('op') == 'state' for c in self.calls), 'window focus must trigger host sync')

    def test_bug3_inline_svg_with_style_and_vars_renders_on_sync_and_history(self):
        """Bug #3: pages with <style> and :root CSS vars render cleanly via server inline_svg on sync & history preview."""
        styled_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<style>:root { --accent: #E24B2B; } .title { fill: var(--accent); }</style>'
            '<rect width="1920" height="1080" fill="#FFFFFF"/>'
            '<text id="heading" class="title" x="120" y="180" font-size="48">Styled V1</text>'
            '</svg>'
        )
        candidate = self.root / 'styled_v1.svg'
        candidate.write_text(styled_svg, encoding='utf-8')
        rev1 = get_page(self.root, 'alpha')['revision']
        res1 = commit(self.root, {
            'op': 'save', 'operation_id': 'bug3_v1', 'page_key': 'alpha',
            'base_revision': rev1, 'author': 'model', 'candidate': str(candidate),
        })
        self.assertTrue(res1['ok'], res1)
        self.page.evaluate("() => onHostChanged(true)")
        self.page.wait_for_function("document.querySelector('#svgStageWrap text')?.textContent === 'Styled V1'")
        self.assertEqual(self.page.locator('#svgStageWrap style').count(), 0)
        self.assertEqual(self.page.locator('#svgStageWrap text').first.get_attribute('fill'), '#E24B2B')

        # Save V2 and preview V1 in history
        styled_svg_v2 = styled_svg.replace('Styled V1', 'Styled V2').replace('#E24B2B', '#0052D9')
        cand2 = self.root / 'styled_v2.svg'
        cand2.write_text(styled_svg_v2, encoding='utf-8')
        res2 = commit(self.root, {
            'op': 'save', 'operation_id': 'bug3_v2', 'page_key': 'alpha',
            'base_revision': res1['revision'], 'author': 'model', 'candidate': str(cand2),
        })
        self.assertTrue(res2['ok'], res2)
        self.page.evaluate("() => onHostChanged(true)")
        self.page.wait_for_function("document.querySelector('#svgStageWrap text')?.textContent === 'Styled V2'")

        self.page.locator('#versionMenu summary').click()
        self.page.locator('#historyRevision').select_option(res1['revision'])
        self.page.wait_for_function("previous && document.querySelector('#svgStageWrap text')?.textContent === 'Styled V1'")
        self.assertEqual(self.page.locator('#svgStageWrap text').first.get_attribute('fill'), '#E24B2B')
        self.assertEqual(self.errors, [])

    def test_bug4_region_hit_info_is_visible(self):
        """Bug #4: #regionHitInfo is visible (no display:none) when annotating an element."""
        self.page.locator('#mark').click()
        box = self.page.locator('#svgStageWrap text').first.bounding_box()
        self.page.mouse.move(box['x'] - 5, box['y'] - 5)
        self.page.mouse.down()
        self.page.mouse.move(box['x'] + box['width'] + 10, box['y'] + box['height'] + 10)
        self.page.mouse.up()
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        self.assertTrue(self.page.locator('#regionHitInfo').is_visible(),
                        '#regionHitInfo must be visible when region dialog opens')
        self.assertIn('Original', self.page.locator('#regionHitInfo').inner_text())

    def test_bug5_multiline_tspan_add_and_remove_lines_round_trip(self):
        """Bug #5: Shift+Enter add/remove lines on multi-line <tspan> round-trip via text_lines without flattening."""
        self.page.locator('#svgStageWrap text').nth(1).locator('tspan').first.dblclick()
        editor = self.page.locator('#inlineCanvasEditor')
        self.assertTrue(editor.is_visible())
        editor.focus()
        editor.press('End')
        editor.press('Shift+Enter')
        editor.type('Line three')
        editor.press('Enter')
        self.assertTrue(self.flush())

        saved_svg = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        multi = next(n for n in saved_svg.iter() if n.tag.endswith('text') and list(n))
        spans = [c for c in multi if c.tag.endswith('tspan')]
        self.assertEqual([s.text for s in spans], ['Line one', 'Line two', 'Line three'])
        self.assertEqual(len(spans), 3)

        # Now remove back down to 1 line
        self.page.locator('#svgStageWrap text').nth(1).locator('tspan').first.dblclick()
        editor.fill('Only single remaining line')
        editor.press('Enter')
        self.assertTrue(self.flush())
        saved_svg2 = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        multi2 = next(n for n in saved_svg2.iter() if n.tag.endswith('text') and list(n))
        spans2 = [c for c in multi2 if c.tag.endswith('tspan')]
        self.assertEqual([s.text for s in spans2], ['Only single remaining line'])

    def test_bug6_effective_svg_replays_delta_font_size_and_rail_uses_pointer_only(self):
        """Bug #6: effectiveSvg replays dx/dy & font_size; rail buttons have no HTML5 draggable conflict."""
        # Check rail has no draggable=true or ondrag* handlers
        rail_drag_props = self.page.evaluate("""() => [...document.querySelectorAll('#rail button')].map(b => ({
          draggable: b.draggable,
          hasDragAttr: b.hasAttribute('draggable'),
          hasOnDragStart: b.ondragstart !== null,
          hasOnDrop: b.ondrop !== null
        }))""")
        self.assertTrue(rail_drag_props)
        for item in rail_drag_props:
            self.assertFalse(item['draggable'])
            self.assertFalse(item['hasDragAttr'])
            self.assertFalse(item['hasOnDragStart'])
            self.assertFalse(item['hasOnDrop'])

        # Edit font size and drag element, then inspect effectiveSvg(page())
        el = self.page.locator('#svgStageWrap text').first
        box = el.bounding_box()
        self.page.keyboard.down('Alt')
        self.page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        self.page.mouse.down()
        self.page.mouse.move(box['x'] + box['width'] / 2 + 40, box['y'] + box['height'] / 2 + 25, steps=5)
        self.page.mouse.up()
        self.page.keyboard.up('Alt')
        self.page.evaluate('() => stepFontSize(4)')

        eff = self.page.evaluate("""() => {
          const doc = effectiveSvg(page());
          const h = [...doc.querySelectorAll('text')].find(t => t.getAttribute('data-orig-id') === 'heading' || t.getAttribute('data-workbench-id') === 'heading');
          return { transform: h?.getAttribute('transform') || '', fontSize: h?.getAttribute('font-size') || '' };
        }""")
        self.assertIn('translate(', eff['transform'])
        self.assertEqual(eff['fontSize'], '52')

    def test_draft_read_uses_review_draft_read_when_available(self):
        """transport uses review.draftRead() when provided by bridge."""
        self.context.add_init_script("""
          window.__draftReadUsed = false;
          const origConnect = window.ReviewBridge.connect;
          window.ReviewBridge.connect = async () => {
            const bridge = await origConnect();
            bridge.draftRead = async () => {
              window.__draftReadUsed = true;
              return { draft: JSON.parse(await window.__readDraft() || 'null') };
            };
            return bridge;
          };
        """)
        self.server_draft = {'review_id': 'r', 'feedback_schema': 2, 'at': '2026-11-29T00:00:00Z',
                             'pages': {'alpha': {'feedback': 'Via draftRead', 'annotations': [], 'assets': [], 'svg_edits': [], 'saved_edits': [], 'notes': '', 'saved_notes': ''}}}
        self.page.reload()
        self.page.wait_for_function("workbenchReady")
        self.assertTrue(self.page.evaluate("() => window.__draftReadUsed"))
        self.assertEqual(self.page.locator('#feedback').input_value(), 'Via draftRead')


@unittest.skipUnless(os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1' and os.environ.get('PPT_BROWSER_TESTS') == '1',
                     'set PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright surface tests')
class TemplateRoutesBrowserTests(unittest.TestCase):
    def test_template_review_and_select_boot_and_submit_in_local_and_dsh_hosts(self):
        import test_template_surface as tpl_fixtures
        from PIL import Image
        from playwright.sync_api import sync_playwright

        fixture = tpl_fixtures.TemplateFixture()
        fixture.setUp()
        root = fixture.root.resolve()
        hosts = []
        try:
            # Prepare template_pack + layout_catalog for template-select as well
            pack = root / PROJECT / 'template_pack'
            write(pack / 'layout_catalog.json', {
                'source': 'demo.pptx',
                'families': [
                    {'family': 'cover', 'label': 'Cover', 'usage': 2, 'representative_page': 1,
                     'source_pages': [1, 2], 'layout_names': ['Cover'],
                     'slots': [{'role': 'title', 'x': 100, 'y': 100, 'width': 800, 'height': 120}]},
                    {'family': 'two_col', 'label': 'Two Column', 'usage': 3, 'representative_page': 2,
                     'source_pages': [3, 4, 5], 'layout_names': ['TwoCol'],
                     'slots': [{'role': 'body', 'x': 100, 'y': 260, 'width': 600, 'height': 400}]},
                ],
            })
            visuals = root / PROJECT / 'template_visuals'
            visuals.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (320, 180), 'white').save(visuals / 'page_001.png')
            Image.new('RGB', (320, 180), 'white').save(visuals / 'page_002.png')

            generate_pack_review(root)
            review_surface.write_surface(root, 'template')
            tpl_host = review_host.start_host(review_surface.surface_path(root, 'template'))
            hosts.append(tpl_host)

            generate_template_select(root)
            review_surface.write_surface(root, 'select')
            sel_host = review_host.start_host(review_surface.surface_path(root, 'select'))
            hosts.append(sel_host)

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                # 1) Template review on local HTTP host + spatial annotation
                page = browser.new_page(viewport={'width': 1440, 'height': 900})
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                page.goto(tpl_host['url'])
                page.wait_for_function("document.documentElement.dataset.workbenchReady === 'true'")
                page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")
                page.locator('#mark').click()
                box = page.locator('#preview').bounding_box()
                page.mouse.move(box['x'] + box['width'] * 0.1, box['y'] + box['height'] * 0.1)
                page.mouse.down()
                page.mouse.move(box['x'] + box['width'] * 0.4, box['y'] + box['height'] * 0.4)
                page.mouse.up()
                page.locator('#regionNote').fill('Logo spacing tight')
                page.get_by_text('添加批注', exact=True).click()
                self.assertEqual(page.locator('.annotation').count(), 1)
                page.locator('#btnDecisionRevise').click()
                page.locator('#deckDispatch').click()
                page.locator('#submitBatchBtn').click()
                page.wait_for_function("() => !document.querySelector('#submitDialog').open")
                written_tpl = read(root / PROJECT / 'template_feedback.json')
                self.assertEqual(written_tpl['provenance']['source'], 'template_review_page')
                self.assertEqual(errors, [])
                page.close()

                # 2) Template review inside simulated DSH postMessage iframe
                (root / '_dsh_harness.html').write_text('''<!doctype html><meta charset="utf-8">
<iframe id="frame" src="/00_template_review.html" style="width:1400px;height:900px"></iframe>
<script>
window.__writes=[];window.__wakes=[];
const frame=document.getElementById('frame');
addEventListener('message',async e=>{
  const d=e.data;if(!d||d.__review!==true)return;
  if(d.type==='hello'){
    frame.contentWindow.postMessage({__review:true,nonce:d.nonce,type:'init',host:'dsh',assetBase:'/',capabilities:[]},'*');
    return;
  }
  if(d.type!=='call')return;
  const reply=v=>frame.contentWindow.postMessage({__review:true,nonce:d.nonce,type:'result',id:d.id,ok:true,value:v},'*');
  if(d.method==='asset'){
    const r=await fetch('/'+d.payload.rel);
    return reply({bytes:new Uint8Array(await r.arrayBuffer()),type:r.headers.get('content-type')||'application/octet-stream'});
  }
  if(d.method==='read'){
    const r=await fetch('/'+d.payload.rel);
    if(!r.ok && d.payload && d.payload.optional) return reply({bytes:new Uint8Array()});
    return reply({bytes:new Uint8Array(await r.arrayBuffer())});
  }
  if(d.method==='write'){window.__writes.push(d.payload);return reply({written:true});}
  if(d.method==='wake'){window.__wakes.push(d.payload);return reply({accepted:true});}
});
</script>''', encoding='utf-8')
                dsh_page = browser.new_page(viewport={'width': 1440, 'height': 950})
                dsh_errors = []
                dsh_page.on('pageerror', lambda err: dsh_errors.append(str(err)))
                dsh_page.goto(tpl_host['url'].replace('00_template_review.html', '_dsh_harness.html'))
                dsh_page.wait_for_function("() => document.querySelector('#frame').contentWindow?.document?.documentElement?.dataset?.workbenchReady === 'true'")
                dsh_page.wait_for_function("() => document.querySelector('#frame').contentWindow.document.querySelector('#bridgeState').textContent.includes('postMessage')")
                self.assertEqual(dsh_errors, [])
                dsh_page.close()

                # 3) Template select on local HTTP host (single-screen card grid)
                sel_page = browser.new_page(viewport={'width': 1440, 'height': 900})
                sel_errors = []
                sel_page.on('pageerror', lambda err: sel_errors.append(str(err)))
                sel_page.goto(sel_host['url'])
                sel_page.wait_for_function("document.documentElement.dataset.workbenchReady === 'true'")
                sel_page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")
                sel_page.locator('.select-card[data-family="cover"] input[type="checkbox"]').uncheck()
                sel_page.locator('#deckDispatch').click()
                sel_page.wait_for_function("document.querySelector('#message').textContent.includes('版式选择已提交')")
                written_sel = read(root / PROJECT / 'layout_selection.json')
                self.assertEqual(written_sel['selected'], ['two_col'])
                self.assertEqual(sel_errors, [])
                sel_page.close()
                browser.close()
        finally:
            for h in hosts:
                review_host.stop_host(h)
            fixture.tearDown()


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for name in sorted(ModularBuilderUnitTests.__dict__):
        if name.startswith('test_'):
            suite.addTest(ModularBuilderUnitTests(name))
    for name in sorted(WorkbenchEngineFixesBrowserTests.__dict__):
        if name.startswith('test_'):
            suite.addTest(WorkbenchEngineFixesBrowserTests(name))
    for name in sorted(TemplateRoutesBrowserTests.__dict__):
        if name.startswith('test_'):
            suite.addTest(TemplateRoutesBrowserTests(name))
    return suite


if __name__ == '__main__':
    unittest.main()
