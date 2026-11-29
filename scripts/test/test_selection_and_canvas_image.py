"""End-to-end Playwright browser tests for Ticket #06:
Selection mode, marquee multi-select, unified drag/nudge/undo-redo,
icon-only contextual bar (text bold/palette, image replace/meet-slice/resize),
and multi-element spatial comment handoff.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / 'test'))

import test_workbench_ui as harness  # noqa: E402
from generate_review_html import generate  # noqa: E402
from project_state import CONTENT, SVG, write  # noqa: E402
from workbench_store import commit, ensure, get_page  # noqa: E402


@unittest.skipUnless(
    os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1' and os.environ.get('PPT_BROWSER_TESTS') == '1',
    'set PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright selection/image tests',
)
class SelectionAndCanvasImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'project'
        write(self.root / CONTENT, {'project': 'Selection test', 'pages': [
            {'page_key': 'alpha', 'title': 'Alpha', 'content': '', 'source_assets': []},
            {'page_key': 'omega', 'title': 'Omega', 'content': '', 'source_assets': []},
        ]})
        (self.root / SVG).mkdir(parents=True)
        Image.new('RGB', (40, 20), 'green').save(self.root / SVG / 'photo.png')
        for key in ('alpha', 'omega'):
            (self.root / SVG / f'{key}.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
                '<rect id="bg" width="1920" height="1080" fill="#FFFFFF"/>'
                '<rect id="card" x="700" y="100" width="320" height="160" fill="#E2E8F0"/>'
                '<text id="heading" x="120" y="180" font-size="48" fill="#0F172A">Original</text>'
                '<text id="multi" x="120" y="300" font-size="32" fill="#334155">'
                '<tspan x="120">Line one</tspan><tspan x="120" dy="40">Line two</tspan></text>'
                '<image id="hero-img" href="photo.png" x="120" y="420" width="400" height="200" preserveAspectRatio="xMidYMid meet"/>'
                '</svg>',
                encoding='utf-8',
            )
        harness.install_fixture_pack(self.root)
        ensure(self.root)

        from playwright.sync_api import sync_playwright
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=True)
        self.context = self.browser.new_context(viewport={'width': 1440, 'height': 950})
        self.calls = []
        self.wakes = []
        self.uploads = []
        self.server_draft = None
        self.errors = []

        def backend(source, body):
            self.calls.append(body)
            return commit(self.root, body, browser=True)

        def handle_upload(source, payload):
            rel = payload['rel']
            raw = bytes(payload['bytes'])
            dest = (self.root / rel).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            sha = hashlib.sha256(raw).hexdigest()
            self.uploads.append({'rel': rel, 'sha256': sha, 'size': len(raw)})
            return {'ok': True, 'path': rel, 'sha256': sha}

        def read_file_bytes(source, rel):
            path = (self.root / rel).resolve()
            if not path.is_file():
                return []
            return list(path.read_bytes())

        self.context.expose_binding('__storeCommand', backend)
        self.context.expose_binding('__wake', lambda source, body: self.wakes.append(body) or {'verified': {'state': 'queued'}})
        self.context.expose_binding('__draft', lambda source, body: self._save_draft(body))
        self.context.expose_binding('__readDraft', lambda source: json.dumps(self.server_draft or {}))
        self.context.expose_binding('__upload', handle_upload)
        self.context.expose_binding('__readFileBytes', read_file_bytes)
        self.context.add_init_script("""
          window.__changedCallbacks = [];
          window.ReviewBridge = { connect: async () => ({
            transport: 'postMessage',
            capabilities: ['command', 'draft', 'asset-upload'],
            command: body => window.__storeCommand(body),
            upload: async (file, rel) => {
              const buf = new Uint8Array(await file.arrayBuffer());
              return await window.__upload({ rel, bytes: Array.from(buf) });
            },
            read: async rel => ({ bytes: await window.__readFileBytes(rel) }),
            asset: async rel => {
              const bytes = await window.__readFileBytes(rel);
              if (!bytes || !bytes.length) {
                return 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="192" height="108"><rect width="192" height="108" fill="white"/></svg>');
              }
              const mime = /\\.jpe?g$/i.test(rel) ? 'image/jpeg' : /\\.webp$/i.test(rel) ? 'image/webp' : 'image/png';
              return URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: mime }));
            },
            draft: body => window.__draft(body),
            readText: async () => window.__readDraft(),
            wake: async body => { const res = await window.__wake(body); return res; },
            on: (event, fn) => window.__changedCallbacks.push(fn)
          }) };
        """)
        generate(self.root, library_root='')
        self.page = self.context.new_page()
        self.page.set_default_timeout(5000)
        self.page.on('pageerror', lambda err: self.errors.append(str(err)))
        self.page.goto((self.root / '02_visual_review.html').as_uri())
        self.page.wait_for_function("typeof canCommand!=='undefined'&&canCommand&&recoveryReady")
        self.page.wait_for_function("document.querySelector('#svgStageWrap svg')!==null")
        self.page.wait_for_function('workbenchReady')

    def _save_draft(self, body):
        self.server_draft = body
        return {'ok': True}

    def flush(self):
        return self.page.evaluate('() => flushWorkbench()')

    def _load_custom_svg(self, key, svg_markup):
        write(self.root / CONTENT, {'project': 'Custom Canvas', 'pages': [
            {'page_key': key, 'title': key, 'content': '', 'source_assets': []},
        ]})
        (self.root / SVG / f'{key}.svg').write_text(svg_markup, encoding='utf-8')
        store_dir = self.root / '_internal' / '06_workbench'
        if store_dir.exists():
            shutil.rmtree(store_dir)
        ensure(self.root)
        generate(self.root, library_root='')
        self.page.goto((self.root / '02_visual_review.html').as_uri())
        self.page.wait_for_function("typeof canCommand!=='undefined'&&canCommand&&recoveryReady")
        self.page.wait_for_function("document.querySelector('#svgStageWrap svg')!==null")
        self.page.wait_for_function('workbenchReady')

    def tearDown(self):
        try:
            self.page.evaluate("""async () => {
              clearTimeout(saveTimer);clearTimeout(draftTimer);
              await Promise.all([...saveQueues.values()]);
              if(draftPromise)await draftPromise;
              if(hostSync)await hostSync;
            }""")
        except Exception:
            pass
        self.context.close()
        self.browser.close()
        self.playwright.stop()
        for _ in range(30):
            try:
                self.tmp.cleanup()
                return
            except OSError:
                time.sleep(0.1)
        self.tmp.cleanup()

    def test_selection_leaf_first_no_group_dynamic_viewbox_bg_skip_and_v_shortcut(self):
        portrait_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1440" viewBox="0 0 1080 1440">'
            '<rect id="bg" x="0" y="0" width="1080" height="1440" fill="#F8FAFC"/>'
            '<g id="card-group">'
            '<rect id="card-box" x="120" y="180" width="420" height="220" fill="#E2E8F0"/>'
            '<text id="card-title" x="160" y="280" font-size="40" fill="#0F172A">'
            '<tspan x="160">Portrait Line 1</tspan><tspan x="160" dy="50">Portrait Line 2</tspan>'
            '</text>'
            '</g>'
            '</svg>'
        )
        self._load_custom_svg('portrait', portrait_svg)

        # Clicking tspan converges to <text>, never <g>
        self.page.locator('#svgStageWrap text tspan').first.click()
        selected_tag = self.page.evaluate("""() => {
          const el = findSvgEl(selectedReviewId);
          return el ? [el.tagName.toLowerCase(), el.getAttribute('data-orig-id')] : null;
        }""")
        self.assertEqual(selected_tag, ['text', 'card-title'])

        # Clicking full-bleed portrait background skips it (>=96% of 1080x1440 viewBox) and clears selection
        svg_box = self.page.locator('#svgStageWrap svg').bounding_box()
        self.page.mouse.click(svg_box['x'] + svg_box['width'] * 0.85, svg_box['y'] + svg_box['height'] * 0.85)
        self.assertIsNone(self.page.evaluate('() => selectedReviewId'))

        # Switch to Annotation mode, then press 'v' to return to Selection mode
        self.page.locator('#mark').click()
        self.assertTrue(self.page.evaluate('() => marking'))
        self.page.keyboard.press('v')
        self.assertFalse(self.page.evaluate('() => marking'))
        self.assertTrue(self.page.locator('#modeSelect').evaluate('el => el.classList.contains("active")'))

    def test_marquee_multiselect_container_skip_and_shift_click_toggle(self):
        # Custom SVG with a >60% area container rect + two small foreground elements
        marquee_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect id="bg" x="0" y="0" width="1920" height="1080" fill="#FFFFFF"/>'
            '<rect id="panel-bg" x="80" y="80" width="1600" height="860" fill="#F1F5F9"/>'
            '<text id="t1" x="200" y="220" font-size="48" fill="#111111">Item One</text>'
            '<text id="t2" x="200" y="340" font-size="48" fill="#111111">Item Two</text>'
            '<rect id="chip" x="1400" y="160" width="160" height="80" fill="#3B82F6"/>'
            '</svg>'
        )
        self._load_custom_svg('marquee', marquee_svg)

        t1 = self.page.locator('#svgStageWrap text').nth(0).bounding_box()
        t2 = self.page.locator('#svgStageWrap text').nth(1).bounding_box()
        svg_box = self.page.locator('#svgStageWrap svg').bounding_box()
        # Drag marquee from empty background margin across t1 and t2 (partially intersecting >60% panel-bg)
        self.page.mouse.move(svg_box['x'] + 8, t1['y'] - 15)
        self.page.mouse.down()
        self.page.mouse.move(max(t1['x'] + t1['width'], t2['x'] + t2['width']) + 20, t2['y'] + t2['height'] + 15, steps=5)
        self.assertTrue(self.page.locator('#marqueeBox').is_visible())
        self.page.mouse.up()
        self.assertFalse(self.page.locator('#marqueeBox').is_visible())

        selected_orig = self.page.evaluate("""() =>
          selectedReviewIds.map(id => findSvgEl(id)?.getAttribute('data-orig-id'))
        """)
        self.assertEqual(set(selected_orig), {'t1', 't2'})

        # Shift+Click chip adds it to selection; Shift+Click t1 removes it
        self.page.keyboard.down('Shift')
        self.page.locator('#svgStageWrap rect[data-orig-id="chip"]').click()
        selected_after_add = self.page.evaluate("""() =>
          selectedReviewIds.map(id => findSvgEl(id)?.getAttribute('data-orig-id'))
        """)
        self.assertEqual(set(selected_after_add), {'t1', 't2', 'chip'})

        self.page.locator('#svgStageWrap text').nth(0).click()
        self.page.keyboard.up('Shift')
        selected_after_remove = self.page.evaluate("""() =>
          selectedReviewIds.map(id => findSvgEl(id)?.getAttribute('data-orig-id'))
        """)
        self.assertEqual(set(selected_after_remove), {'t2', 'chip'})

        # Dragging a marquee that fully encloses panel-bg DOES select panel-bg too
        svg_box = self.page.locator('#svgStageWrap svg').bounding_box()
        self.page.mouse.move(svg_box['x'] + 4, svg_box['y'] + 4)
        self.page.mouse.down()
        self.page.mouse.move(svg_box['x'] + svg_box['width'] - 4, svg_box['y'] + svg_box['height'] - 4, steps=5)
        self.page.mouse.up()
        enclosed_ids = self.page.evaluate("""() =>
          selectedReviewIds.map(id => findSvgEl(id)?.getAttribute('data-orig-id'))
        """)
        self.assertIn('panel-bg', enclosed_ids)
        self.assertNotIn('bg', enclosed_ids)

    def test_multi_drag_arrow_nudge_debounced_undo_redo_and_delete(self):
        # Select heading and multi-line text together via Shift+Click
        self.page.locator('#svgStageWrap text[data-orig-id="heading"]').click()
        self.page.keyboard.down('Shift')
        self.page.locator('#svgStageWrap text[data-orig-id="multi"] tspan').first.click()
        self.page.keyboard.up('Shift')
        self.assertEqual(self.page.evaluate('() => selectedReviewIds.length'), 2)

        # Unified multi-element drag moves both elements by the same dx/dy
        b1_before = self.page.locator('#svgStageWrap text[data-orig-id="heading"]').bounding_box()
        b2_before = self.page.locator('#svgStageWrap text[data-orig-id="multi"]').bounding_box()
        self.page.keyboard.down('Alt')
        self.page.mouse.move(b1_before['x'] + b1_before['width'] / 2, b1_before['y'] + b1_before['height'] / 2)
        self.page.mouse.down()
        self.page.mouse.move(b1_before['x'] + b1_before['width'] / 2 + 50, b1_before['y'] + b1_before['height'] / 2 + 30, steps=4)
        self.page.mouse.up()
        self.page.keyboard.up('Alt')

        b1_after = self.page.locator('#svgStageWrap text[data-orig-id="heading"]').bounding_box()
        b2_after = self.page.locator('#svgStageWrap text[data-orig-id="multi"]').bounding_box()
        self.assertGreater(b1_after['x'] - b1_before['x'], 20)
        self.assertAlmostEqual(b1_after['x'] - b1_before['x'], b2_after['x'] - b2_before['x'], delta=2.0)
        self.assertAlmostEqual(b1_after['y'] - b1_before['y'], b2_after['y'] - b2_before['y'], delta=2.0)

        dx_after_drag = self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dx")

        # Arrow-key nudge burst (3x ArrowRight + 1x Shift+ArrowDown = +3 dx, +10 dy) collapses into ONE undo step
        self.page.keyboard.press('ArrowRight')
        self.page.keyboard.press('ArrowRight')
        self.page.keyboard.press('ArrowRight')
        self.page.keyboard.press('Shift+ArrowDown')
        dx_after_nudge = self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dx")
        dy_after_nudge = self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dy")
        self.assertEqual(dx_after_nudge, dx_after_drag + 3)
        self.assertEqual(self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'multi').dx"), dx_after_drag + 3)

        # Single Meta+Z (or Control+Z) undoes the entire nudge burst in one step
        mod = 'Meta' if sys.platform == 'darwin' else 'Control'
        self.page.keyboard.press(f'{mod}+z')
        self.assertEqual(self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dx"), dx_after_drag)
        self.assertFalse(self.page.locator('#redoEditBtn').is_disabled())

        # Redo via shortcut (Cmd/Ctrl+Shift+Z) restores the nudge
        self.page.keyboard.press(f'{mod}+Shift+z')
        self.assertEqual(self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dx"), dx_after_drag + 3)
        self.assertEqual(self.page.evaluate("() => state.alpha.svg_edits.find(r => r.review_id === 'heading').dy"), dy_after_nudge)

        # Delete via Backspace removes both selected elements; Undo + Redo via buttons work cleanly
        self.page.keyboard.press('Backspace')
        self.assertEqual(self.page.locator('#svgStageWrap text:visible').count(), 0)
        self.page.locator('#undoEditBtn').click()
        self.assertEqual(self.page.locator('#svgStageWrap text:visible').count(), 2)
        self.page.locator('#redoEditBtn').click()
        self.assertEqual(self.page.locator('#svgStageWrap text:visible').count(), 0)
        self.page.locator('#undoEditBtn').click()
        self.assertTrue(self.flush())
        self.assertEqual(self.errors, [])

    def test_icon_bar_modes_text_bold_palette_and_multi_comment(self):
        # 1) Select <text>: shows A-, size, A+, Bold, Color swatch, Comment, Delete; hides image & count badge
        self.page.locator('#svgStageWrap text[data-orig-id="heading"]').click()
        self.assertTrue(self.page.locator('#microEditBar').is_visible())
        for sel in ('#fontDecBtn', '#fontSizeLabel', '#fontIncBtn', '#fontBoldBtn', '#textColorBtn', '#commentElBtn', '#deleteElBtn'):
            self.assertTrue(self.page.locator(sel).is_visible(), f'{sel} must be visible for <text>')
        for sel in ('#imgReplaceBtn', '#imgFitToggleBtn', '#multiSelectBadge', '#colorPalettePopover'):
            self.assertFalse(self.page.locator(sel).is_visible(), f'{sel} must be hidden for <text>')

        # Bold toggle + Palette color pick persist via flush() into workbench_store
        self.page.locator('#fontBoldBtn').click()
        self.assertEqual(self.page.locator('#fontBoldBtn').get_attribute('aria-pressed'), 'true')
        self.page.locator('#textColorBtn').click()
        self.assertTrue(self.page.locator('#colorPalettePopover').is_visible())
        swatches = self.page.locator('#colorPalettePopover .color-swatch-btn')
        titles = [swatches.nth(i).get_attribute('title') for i in range(swatches.count())]
        for required in ('#111111', '#FFFFFF', '#6B7280', '#E2E8F0'):
            self.assertIn(required, titles)
        self.page.locator('#colorPalettePopover .color-swatch-btn[title="#6B7280"]').click()
        self.assertFalse(self.page.locator('#colorPalettePopover').is_visible())
        self.assertEqual(self.page.locator('#svgStageWrap text[data-orig-id="heading"]').get_attribute('fill'), '#6B7280')
        self.assertTrue(self.flush())

        stored = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        heading = next(n for n in stored.iter() if n.get('id') == 'heading')
        self.assertEqual(heading.get('font-weight'), '700')
        self.assertEqual(heading.get('fill'), '#6B7280')

        # 2) Select other single element (<rect id="card">): only Comment + Delete
        self.page.locator('#svgStageWrap rect[data-orig-id="card"]').click()
        for sel in ('#commentElBtn', '#deleteElBtn'):
            self.assertTrue(self.page.locator(sel).is_visible())
        for sel in ('#fontDecBtn', '#fontSizeLabel', '#fontIncBtn', '#fontBoldBtn', '#textColorBtn', '#imgReplaceBtn', '#imgFitToggleBtn', '#multiSelectBadge'):
            self.assertFalse(self.page.locator(sel).is_visible())

        # 3) Multi-select 2 items: shows count badge [2], Comment, Delete; clicking [💬] opens dialog with both IDs
        self.page.keyboard.down('Shift')
        self.page.locator('#svgStageWrap text[data-orig-id="heading"]').click()
        self.page.keyboard.up('Shift')
        self.assertTrue(self.page.locator('#multiSelectBadge').is_visible())
        self.assertEqual(self.page.locator('#multiSelectBadge').inner_text(), '2')
        for sel in ('#fontDecBtn', '#fontBoldBtn', '#textColorBtn', '#imgReplaceBtn', '#imgFitToggleBtn'):
            self.assertFalse(self.page.locator(sel).is_visible())

        self.page.locator('#commentElBtn').click()
        self.page.wait_for_selector('#regionDialog:not([hidden])')
        target_ids = self.page.evaluate('() => pendingTargets.map(t => t.review_id)')
        self.assertEqual(set(target_ids), {'card', 'heading'})
        self.assertEqual(self.errors, [])

    def test_canvas_image_replace_meet_slice_toggle_and_proportional_resize(self):
        # Select <image>
        img_loc = self.page.locator('#svgStageWrap image[data-orig-id="hero-img"]')
        img_loc.click()
        for sel in ('#imgReplaceBtn', '#imgFitToggleBtn', '#commentElBtn', '#deleteElBtn'):
            self.assertTrue(self.page.locator(sel).is_visible(), f'{sel} must be visible for <image>')
        for sel in ('#fontDecBtn', '#fontBoldBtn', '#textColorBtn', '#multiSelectBadge'):
            self.assertFalse(self.page.locator(sel).is_visible())
        self.assertEqual(self.page.locator('#elHighlightBox .el-resize-handle:visible').count(), 4)

        # Toggle meet -> slice and persist
        self.page.locator('#imgFitToggleBtn').click()
        self.assertEqual(img_loc.get_attribute('preserveAspectRatio'), 'xMidYMid slice')
        self.assertTrue(self.flush())
        stored_slice = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        img_node = next(n for n in stored_slice.iter() if n.get('id') == 'hero-img')
        self.assertEqual(img_node.get('preserveAspectRatio'), 'xMidYMid slice')

        # Drag SE corner handle to resize proportionally (original 400x200 => 2:1 ratio)
        se_box = self.page.locator('#elHighlightBox .el-resize-handle[data-corner="se"]').bounding_box()
        self.page.mouse.move(se_box['x'] + se_box['width'] / 2, se_box['y'] + se_box['height'] / 2)
        self.page.mouse.down()
        self.page.mouse.move(se_box['x'] + se_box['width'] / 2 + 80, se_box['y'] + se_box['height'] / 2 + 10, steps=5)
        self.page.mouse.up()
        new_w = float(img_loc.get_attribute('width'))
        new_h = float(img_loc.get_attribute('height'))
        self.assertGreater(new_w, 400)
        self.assertAlmostEqual(new_w / new_h, 2.0, delta=0.05)
        self.assertTrue(self.flush())
        stored_resized = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        img_resized = next(n for n in stored_resized.iter() if n.get('id') == 'hero-img')
        self.assertEqual(float(img_resized.get('width')), new_w)
        self.assertEqual(float(img_resized.get('height')), new_h)

        # Replace canvas image via file input upload -> immediate DOM update + kind:"image" frozen in Store
        new_png = Path(self.root / 'replacement.png')
        Image.new('RGB', (60, 30), 'blue').save(new_png)
        expected_sha = hashlib.sha256(new_png.read_bytes()).hexdigest()
        self.page.locator('#canvasImageFile').set_input_files(str(new_png))
        self.page.wait_for_function("() => state.alpha.svg_edits.some(e => e.review_id === 'hero-img' && e.asset_rel)")
        href_after = img_loc.get_attribute('href') or ''
        self.assertTrue(href_after.startswith('data:image/png'), f'Expected immediate WYSIWYG data URL, got {href_after[:40]}')
        self.assertTrue(self.flush())

        image_saves = [c for c in self.calls if c.get('op') == 'save' and any(e.get('kind') == 'image' and e.get('asset_rel') for e in c.get('edits', []))]
        self.assertTrue(image_saves, 'Replacing canvas image must save via kind:"image"')
        page_rec = get_page(self.root, 'alpha')
        self.assertEqual(page_rec['protected']['hero-img']['asset_sha256'], expected_sha)
        frozen_assets = [a for a in page_rec['assets'] if a.get('sha256') == expected_sha]
        self.assertTrue(frozen_assets, f'Expected frozen asset with sha {expected_sha}, got {page_rec["assets"]}')
        self.assertTrue((Path(page_rec['svg_path']).parent / frozen_assets[0]['path']).is_file())

        # Also test drag-and-drop image replacement directly onto the canvas <image>
        drop_png = Path(self.root / 'dropped.png')
        Image.new('RGB', (80, 40), 'red').save(drop_png)
        drop_bytes = list(drop_png.read_bytes())
        drop_sha = hashlib.sha256(bytes(drop_bytes)).hexdigest()
        img_box = img_loc.bounding_box()
        self.page.evaluate("""async ({ x, y, bytes }) => {
          const file = new File([new Uint8Array(bytes)], 'dropped.png', { type: 'image/png' });
          const dt = new DataTransfer();
          dt.items.add(file);
          const target = document.elementFromPoint(x, y);
          target.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, clientX: x, clientY: y, dataTransfer: dt }));
        }""", {'x': img_box['x'] + img_box['width'] / 2, 'y': img_box['y'] + img_box['height'] / 2, 'bytes': drop_bytes})
        self.page.wait_for_function(f"() => state.alpha.svg_edits.some(e => e.review_id === 'hero-img' && e.asset_ver === '{drop_sha[:12]}')")
        self.assertTrue(self.flush())
        self.assertEqual(get_page(self.root, 'alpha')['protected']['hero-img']['asset_sha256'], drop_sha)

        # Multi-line tspan Shift+Enter add/remove preserves text_lines
        self.page.locator('#svgStageWrap text[data-orig-id="multi"] tspan').first.dblclick()
        editor = self.page.locator('#inlineCanvasEditor')
        editor.focus()
        editor.press('End')
        editor.press('Shift+Enter')
        editor.type('Line three')
        editor.press('Enter')
        self.assertTrue(self.flush())
        saved_tree = ET.fromstring(get_page(self.root, 'alpha')['svg'])
        multi_el = next(n for n in saved_tree.iter() if n.get('id') == 'multi')
        self.assertEqual([c.text for c in multi_el if c.tag.endswith('tspan')], ['Line one', 'Line two', 'Line three'])
        self.assertEqual(self.errors, [])

    def test_undo_history_capped_at_25_steps(self):
        self.page.locator('#svgStageWrap text[data-orig-id="heading"]').click()
        for _ in range(30):
            self.page.evaluate('() => stepFontSize(1)')
        hist_len = self.page.evaluate('() => state.alpha.edit_history.length')
        self.assertEqual(hist_len, 25)
        self.assertEqual(self.errors, [])


if __name__ == '__main__':
    unittest.main()
