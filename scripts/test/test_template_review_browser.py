"""模板审阅面的真浏览器验收（可选：`PPT_BROWSER_TESTS=1`）。

**用真项目跑**（不是自造 fixture）：`PPT_TEMPLATE_PROJECT` 指一个有真模板（fidelity registry
＋ canvas）的项目，例如 `/path/to/your/ppt-project`。**没有内置默认值 —— 不设就 skip**
（仓库里不留任何本机路径）。测试把它**拷到临时目录**再动，原项目只读。

要证明的事（模板面接缝化的验收）：
  ① **页面真的画出来了**：5 个 Layout 卡（服务端渲染）+ 内联 canvas + 三选一决定 + 动作条，
     而且**不依赖握手**（R12：加载后先断言内容，不等"已连接"）；
  ② 决定经桥提交 → `template_feedback.json` 原样落盘 + `wake` 带**决定**；`next` 收件，
     派生量（approved / discarded_layouts / revision_layouts）由 **Skill** 重算；
  ③ **停干净**：宿主停掉之后那个端口不再应答；
  ④ **反面对照**：把 `connect()` 换成永不返回 → 仍须完整画出 + 自述"只读"；
  ⑤ **陈旧**：审阅页重建之后，旧页提交要被页面拦住，收件判 `stale`，发布闸门拒绝；
  ⑥ **插件路径**：postMessage 那三种动作（asset / write / wake / read）走一遍（父页面当宿主）；
  ⑦ **旧规则回放**：按 `page_manifest.template_intake.mode` 推 expected_layouts 会把一份
     完全合法的提交判死 —— 这就是"一处事实只有一个来源"要修的那件事。
所有决定都是合成测试数据。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))          # scripts/
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'orchestrate'))
sys.path.insert(0, str(Path(__file__).resolve().parent))            # scripts/test/
from project_state import PROJECT, read  # noqa: E402
from ppt_pipeline import template_review  # noqa: E402
import review_surface  # noqa: E402
import template_feedback  # noqa: E402
from lib.planners_modules import resolve_module  # noqa: E402
sys.path.insert(0, str(resolve_module('planners-review-core') / 'scripts' / 'lib'))
import review_host  # noqa: E402

def real_project():
    """有真模板的项目由 `PPT_TEMPLATE_PROJECT` 给出（如 `/path/to/your/ppt-project`）。

    **没有内置默认值**：不设、或指向的目录里没有 v2 `template_pack`，就返回 None → 测试 skip。
    仓库里不留任何本机路径。
    """
    given = os.environ.get('PPT_TEMPLATE_PROJECT')
    if not given:
        return None
    path = Path(given)
    pack = path / PROJECT / 'template_pack' / 'tokens.css'
    return path if pack.is_file() else None


PLUGIN_HARNESS = '''<!doctype html><meta charset="utf-8"><title>插件路径的父页面（宿主）</title>
<style>iframe{width:1400px;height:900px;border:1px solid #888}body{font:14px -apple-system,sans-serif}</style>
<p id="log">插件路径宿主：实现 asset / write / wake / read 三件事</p>
<iframe id="frame" src="/00_template_review.html"></iframe>
<script>
// 父页面＝宿主。它只做三件事：把字节搬给页面、把提交原样落盘（转给本机记录）、把人叫醒。
// 这里没有服务器可写盘，所以 write 把 payload 存在 window 上，测试从外面读。
const calls=[];
window.__hostCalls=calls;
const frame=document.getElementById('frame');
addEventListener('message',async(event)=>{
  const data=event.data;
  if(!data||data.__review!==true)return;
  if(data.type==='hello'){
    frame.contentWindow.postMessage({__review:true,nonce:data.nonce,type:'init',
      host:'plugin-harness',assetBase:'/',surface:{id:'planners-ppt-hell/template'},
      capabilities:[]},'*');
    return;
  }
  if(data.type!=='call')return;
  const {id,method,payload}=data;
  const reply=(value)=>frame.contentWindow.postMessage({__review:true,nonce:data.nonce,type:'result',id,ok:true,value},'*');
  const fail=(error)=>frame.contentWindow.postMessage({__review:true,nonce:data.nonce,type:'result',id,ok:false,error},'*');
  try{
    calls.push({method,payload});
    if(method==='asset'){
      const response=await fetch('/'+payload.rel);
      if(!response.ok)throw new Error('asset '+response.status);
      const buffer=await response.arrayBuffer();
      return reply({bytes:new Uint8Array(buffer),type:response.headers.get('content-type')||'application/octet-stream'});
    }
    if(method==='read'){
      const response=await fetch('/'+payload.rel);
      if(!response.ok)throw new Error('read '+response.status);
      return reply({bytes:new Uint8Array(await response.arrayBuffer())});
    }
    if(method==='write'){window.__hostWrites=(window.__hostWrites||[]).concat([payload]);return reply({written:true});}
    if(method==='wake'){
      // 插件宿主不但接受，还会**核过**：回一个 verified，页面就该说"已在会话日志里核对"
      return reply({accepted:true,verified:{where:'session-log',seq:7,target:'agent/inbox/spliced',
        requestId:'harness-1',equalsWakeText:true}});
    }
    return fail('这个宿主不做 '+method);
  }catch(error){return fail(String(error&&error.message||error))}
});
</script>'''


@unittest.skipUnless(os.environ.get('PPT_BROWSER_TESTS') == '1', 'set PPT_BROWSER_TESTS=1 for local browser/interface smoke')
class TemplateReviewBrowserTests(unittest.TestCase):
    def setUp(self):
        self.real = real_project()
        if self.real is None:
            self.skipTest('需要一个真有模板的项目：设 PPT_TEMPLATE_PROJECT（含 _internal/00_project/template_pack/tokens.css）')
        self.temp = Path(tempfile.mkdtemp(prefix='template-review-'))
        self.root = self.temp / 'project'
        shutil.copytree(self.real, self.root)                    # 原项目只读：全程在副本上跑
        self.hosts = []

    def tearDown(self):
        for state in self.hosts:
            try:
                review_host.stop_host(state)
            except ValueError:
                pass
        shutil.rmtree(self.temp, ignore_errors=True)

    def start(self):
        review_surface.write_surface(self.root, 'template')
        review_surface.validate_surface(self.root, 'template')
        state = review_host.start_host(review_surface.surface_path(self.root, 'template'))
        self.hosts.append(state)
        return state

    def fill(self, page, decisions, overall=''):
        """Click per-layout Pass/Revise/Discard controls in the shared workbench panel."""
        for layout, (choice, note) in decisions.items():
            page.locator(f'#rail button[data-key="{layout}"]').click()
            page.locator(f'#templateDecisionButtons button[data-choice="{choice}"]').click()
            if note:
                page.locator('#feedback').fill(note)
        if overall:
            page.locator('#overall').fill(overall)

    def test_the_template_page_through_the_seam(self):
        template_review(self.root, surface_only=True)             # 生成页面 + 写 surface（不起宿主）
        state = self.start()
        layouts = json.loads((self.root / PROJECT / 'template_review_snapshot.json').read_text(encoding='utf-8'))['layouts']
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(state['url'])

            # ① 页面真的画出来了 —— **不等"已连接"**（内容不许挂在握手上）
            self.assertEqual(page.locator('#rail button[data-key]').count(), len(layouts), '每个 Layout 在左轨有一项')
            self.assertEqual(page.locator('#svgStageWrap svg').count(), 1, '当前选中 Layout 的 canvas 是内联进 HTML 的')
            self.assertEqual(page.locator('#templateDecisionButtons button').count(), 3)
            self.assertTrue(page.locator('#deckDispatch').is_visible())
            self.assertTrue(page.locator('#reload').is_visible(), '永久 ⟳ 出口要在（R11）')
            page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")

            # ② 提交一份混合决定（4 通过 / 1 返修）→ 文件落盘 + wake 带决定
            target = layouts[3] if len(layouts) > 3 else layouts[-1]
            decisions = {layout: ('revise', '标题下移 8px，与内容栅格对齐') if layout == target else ('pass', '') for layout in layouts}
            self.fill(page, decisions)
            page.locator('#deckDispatch').click()
            page.locator('#submitBatchBtn').click()
            page.wait_for_function("() => !document.querySelector('#submitDialog').open")
            written = read(self.root / PROJECT / 'template_feedback.json')
            self.assertEqual({k: v['decision'] for k, v in written['layouts'].items()},
                             {k: v[0] for k, v in decisions.items()})
            self.assertEqual(written['provenance']['source'], 'template_review_page')
            log = [json.loads(line) for line in (review_surface.surface_path(self.root, 'template').parent / 'wake-log.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertIn('返修', log[-1]['text'])
            self.assertIn('重建模板', log[-1]['text'])

            # 收件：派生量由 Skill 重算（页面写的 approved 不算数）
            consumed = template_feedback.consume(self.root)
            intake = {
                'revision_layouts': consumed['summary']['revision_layouts'],
                'passed': consumed['summary']['passed'],
                'all_pass': consumed['summary']['all_pass'],
                'errors': consumed['errors'],
            }
            self.assertEqual(intake['revision_layouts'], [target])
            self.assertEqual(intake['passed'], sorted(k for k in layouts if k != target))
            self.assertFalse(intake['all_pass'])
            self.assertEqual(read(self.root / PROJECT / 'template_feedback.json')['approved'], False)
            self.assertEqual(intake['errors'], [])

            # ⑦ 旧规则回放：按 manifest 推 expected_layouts → 同一份**合法**提交被判死（红对照）
            mode = read(self.root / PROJECT / 'page_manifest.json', {}).get('template_intake', {}).get('mode')
            old_expected = ['reference_system'] if mode != 'fidelity' else layouts
            new_errors, _ = template_feedback.validate(self.root, written)
            old_errors, _ = template_feedback.validate(self.root, written, expected=old_expected)
            self.assertEqual(new_errors, [], '按快照推（与页面同源）：这份提交合法')
            self.assertEqual(template_feedback.expected_layouts(self.root), layouts)
            if set(old_expected) != set(layouts):
                self.assertTrue(old_errors, '旧规则必须判它不合法 —— 这就是要修的那件事')

            # ④ 反面对照：connect 永不返回 → 仍画出来 + 自述只读
            stalled = browser.new_page(viewport={'width': 1440, 'height': 900})
            stalled.add_init_script('''
                Object.defineProperty(window, 'ReviewBridge', { configurable: true,
                  set(v) { if (v && v.connect) { v.connect = function () { return new Promise(function () {}); }; } this.__rb = v; },
                  get() { return this.__rb; } });
            ''')
            stalled.goto(state['url'])
            self.assertEqual(stalled.locator('#rail button[data-key]').count(), len(layouts), '握手不落地也必须有左轨')
            self.assertEqual(stalled.locator('#svgStageWrap svg').count(), 1)
            stalled.wait_for_function("document.querySelector('#bridgeState').textContent.includes('只读')", timeout=10000)
            self.assertTrue(stalled.locator('#reload').is_visible())

            # ⑥ 插件路径：父页面当宿主，postMessage 三种动作走一遍
            (self.root / '_plugin_harness.html').write_text(PLUGIN_HARNESS, encoding='utf-8')
            harness = browser.new_page(viewport={'width': 1440, 'height': 980})
            harness.goto(state['url'].replace('00_template_review.html', '_plugin_harness.html'))
            frame = harness.frame_locator('#frame')
            frame.locator('#rail button[data-key]').first.wait_for()
            self.assertEqual(frame.locator('#rail button[data-key]').count(), len(layouts), '插件路径也要画出左轨')
            harness.wait_for_function("document.querySelector('#frame').contentWindow.document.querySelector('#bridgeState').textContent.includes('已连接')")
            methods = harness.evaluate("() => window.__hostCalls.map(call => call.method)")
            self.assertIn('read', methods, '插件路径下页面要经宿主读快照（陈旧判据）')
            iframe = [one for one in harness.frames if one != harness.main_frame][0]
            probed = iframe.evaluate("() => review.asset('_internal/00_project/template_review_snapshot.json')")
            self.assertTrue(str(probed).startswith('blob:'), '经宿主拿到的资产要是帧内 blob（不透明帧里不能走 HTTP）')
            self.fill(frame, {layout: ('pass', '') for layout in layouts})
            frame.locator('#deckDispatch').click()
            frame.locator('#templateNameInput').fill('某品牌测试模板')
            frame.locator('#overall').fill('')
            frame.locator('#submitBatchBtn').click()
            harness.wait_for_function("() => (window.__hostWrites||[]).length > 0")
            writes = harness.evaluate("() => window.__hostWrites.map(write => ({review_id: write.review_id, approved: write.approved, action: write.submission_action}))")
            wakes = [call for call in harness.evaluate("() => window.__hostCalls") if call['method'] == 'wake']
            self.assertTrue(writes and writes[0]['review_id'])
            self.assertTrue(wakes)
            self.assertIn('全部通过', wakes[0]['payload']['text'])
            self.assertIn('已在会话日志里核对', frame.locator('#message').inner_text())
            harness.close(); stalled.close(); page.close()

            # ⑤ 陈旧：重建审阅页之后，旧页提交要被拦住 + 收件判 stale + 发布闸门拒绝
            (self.root / '_stale_page.html').write_bytes((self.root / '00_template_review.html').read_bytes())
            template_review(self.root, surface_only=True)
            stale_page = browser.new_page(viewport={'width': 1440, 'height': 900})
            stale_page.goto(state['url'].replace('00_template_review.html', '_stale_page.html'))
            stale_page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")
            stale_page.wait_for_function("() => !document.querySelector('#staleNote').hidden", timeout=10000)
            before = (self.root / PROJECT / 'template_feedback.json').read_text(encoding='utf-8')
            self.assertTrue(stale_page.locator('#deckDispatch').is_disabled())
            stale_page.wait_for_timeout(300)
            after = (self.root / PROJECT / 'template_feedback.json').read_text(encoding='utf-8')
            self.assertEqual(before, after, '陈旧页面不许把新文件覆盖掉')
            stale_page.close(); browser.close()
        self.assertEqual(errors, [], '页面不该有 JS 报错')

        # ③ 停干净：端口放掉
        review_host.stop_host(state)
        self.hosts = [one for one in self.hosts if one is not state]
        served = True
        try:
            urllib.request.urlopen(state['url'], timeout=2).read()
        except (urllib.error.URLError, OSError):
            served = False
        self.assertFalse(served, '停完之后那个端口不该还在应答：'+state['url'])


@unittest.skipUnless(os.environ.get('PPT_BROWSER_TESTS') == '1' and os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1',
                     'set PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright template tests')
class TemplateSelectGridBrowserTests(unittest.TestCase):
    """Seam 3: single-screen multi-select card grid in local HTTP and simulated DSH postMessage hosts."""

    def setUp(self):
        from PIL import Image
        from apply_layout_selection import apply_selection
        from generate_template_select_html import generate as generate_select
        from project_state import write

        self.apply_selection = apply_selection
        self.temp = Path(tempfile.mkdtemp(prefix='template-select-grid-'))
        self.root = self.temp / 'project'
        self.project = self.root / PROJECT
        pack = self.project / 'template_pack'
        (pack / 'primitives').mkdir(parents=True)
        (pack / 'previews').mkdir(parents=True)
        (pack / 'tokens.css').write_text(':root { --bg: #ffffff; --ink: #111111; }\n', encoding='utf-8')
        (pack / 'SPEC.md').write_text('# Select Test Pack\n', encoding='utf-8')
        visuals = self.project / 'template_visuals'
        visuals.mkdir(parents=True)
        for idx in (1, 2, 3):
            Image.new('RGB', (320, 180), 'white').save(visuals / f'page_{idx:03d}.png')

        families = [
            {'family': 'cover', 'label': '封面版式', 'usage': 1, 'representative_page': 1,
             'source_pages': [1], 'layout_names': ['Cover'],
             'slots': [{'role': 'title', 'x': 120, 'y': 220, 'width': 900, 'height': 140}]},
            {'family': 'two_columns', 'label': '双栏对比', 'usage': 4, 'representative_page': 2,
             'source_pages': [2, 3, 5, 7], 'layout_names': ['Two Content'],
             'slots': [{'role': 'title', 'x': 100, 'y': 80, 'width': 1200, 'height': 90},
                       {'role': 'body', 'x': 100, 'y': 220, 'width': 800, 'height': 600}]},
            {'family': 'chart', 'label': '数据图表', 'usage': 2, 'representative_page': 3,
             'source_pages': [4, 6], 'layout_names': ['Chart Focus'],
             'slots': [{'role': 'chart', 'x': 160, 'y': 200, 'width': 1500, 'height': 700}]},
        ]
        write(pack / 'layout_catalog.json', {'source': 'demo_brand.pptx', 'families': families})
        write(pack / 'layouts.json', {
            'layouts': [
                {'layout_id': f['family'], 'name': f['label'], 'family': f['family'],
                 'usage': f['usage'], 'source_pages': f['source_pages'],
                 'preview': f'../template_visuals/page_{f["representative_page"]:03d}.png',
                 'primitive': f'primitives/{f["family"]}.svg', 'slots': f['slots'], 'selected': True}
                for f in families
            ]
        })
        for f in families:
            (pack / 'primitives' / f'{f["family"]}.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
                '<rect width="1920" height="1080" fill="#ffffff"/></svg>',
                encoding='utf-8',
            )
        generate_select(self.root)
        review_surface.write_surface(self.root, 'select')
        self.host = review_host.start_host(review_surface.surface_path(self.root, 'select'))

    def tearDown(self):
        try:
            review_host.stop_host(self.host)
        except ValueError:
            pass
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_single_screen_grid_filter_bulk_toggles_and_submit_both_hosts(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # 1) Local HTTP host
            page = browser.new_page(viewport={'width': 1360, 'height': 900})
            errors = []
            page.on('pageerror', lambda err: errors.append(str(err)))
            page.goto(self.host['url'])
            page.wait_for_function("document.documentElement.dataset.workbenchReady === 'true'")
            page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")

            # All 3 cards rendered side by side in a single screen (no left rail)
            self.assertTrue(page.locator('#templateSelectView').is_visible())
            self.assertTrue(page.locator('.workspace').is_hidden())
            cards = page.locator('#templateSelectGrid .select-card')
            self.assertEqual(cards.count(), 3)
            # Each card shows title, hydrated PNG source preview, slot wireframe SVG, and usage count
            self.assertEqual(page.locator('#templateSelectGrid .select-pane-skeleton svg').count(), 3)
            page.wait_for_function("() => [...document.querySelectorAll('#templateSelectGrid .select-pane-source img')].every(img => img.complete && img.naturalWidth > 0)")
            self.assertIn('4', page.locator('.select-card[data-family="two_columns"]').inner_text())

            # Toggle global preview mode to skeleton-only and back to both
            page.locator('.select-view-tabs button[data-preview-mode="skeleton"]').click()
            self.assertFalse(page.locator('.select-card[data-family="cover"] .select-pane-source').is_visible())
            self.assertTrue(page.locator('.select-card[data-family="cover"] .select-pane-skeleton').is_visible())
            page.locator('.select-view-tabs button[data-preview-mode="both"]').click()
            self.assertTrue(page.locator('.select-card[data-family="cover"] .select-pane-source').is_visible())

            # Search filter narrows grid live
            page.locator('#selectSearch').fill('图表')
            self.assertEqual(page.locator('#templateSelectGrid .select-card:visible').count(), 1)
            page.locator('#selectSearch').fill('')
            self.assertEqual(page.locator('#templateSelectGrid .select-card:visible').count(), 3)

            # Uncheck one card, invert, then select all, then uncheck cover & chart -> submit only two_columns
            page.locator('.select-card[data-family="cover"] input[type="checkbox"]').uncheck()
            page.locator('#invertSelectBtn').click()
            self.assertTrue(page.locator('.select-card[data-family="cover"] input[type="checkbox"]').is_checked())
            self.assertFalse(page.locator('.select-card[data-family="two_columns"] input[type="checkbox"]').is_checked())
            page.locator('#selectAllBtn').click()
            self.assertEqual(page.locator('#templateSelectGrid .select-card input[type="checkbox"]:checked').count(), 3)

            page.locator('.select-card[data-family="cover"] input[type="checkbox"]').uncheck()
            page.locator('.select-card[data-family="chart"] input[type="checkbox"]').uncheck()
            # Zero-selection must warn and not write
            page.locator('.select-card[data-family="two_columns"] input[type="checkbox"]').uncheck()
            page.locator('#deckDispatch').click()
            page.wait_for_function("document.querySelector('#message').textContent.includes('至少收一个版式')")
            self.assertFalse((self.project / 'layout_selection.json').exists())

            page.locator('.select-card[data-family="two_columns"] input[type="checkbox"]').check()
            page.locator('#deckDispatch').click()
            page.wait_for_function("document.querySelector('#message').textContent.includes('版式选择已提交')")

            written = read(self.project / 'layout_selection.json')
            self.assertEqual(written['selected'], ['two_columns'])
            self.assertEqual(set(written['families']), {'cover', 'two_columns', 'chart'})
            self.assertFalse(written['families']['cover']['selected'])
            self.assertTrue(written['families']['two_columns']['selected'])
            self.assertEqual(written['provenance']['source'], 'template_select_page')
            # Contract verified directly with apply_layout_selection.py
            applied = self.apply_selection(self.root)
            self.assertEqual(applied['selected'], ['two_columns'])
            self.assertEqual(errors, [])
            page.close()

            # 2) Simulated DSH postMessage iframe host
            dsh_harness = PLUGIN_HARNESS.replace('/00_template_review.html', '/00_template_select.html').replace(
                "id:'planners-ppt-hell/template'", "id:'planners-ppt-hell/template-select'"
            )
            (self.root / '_select_dsh.html').write_text(dsh_harness, encoding='utf-8')
            dsh_page = browser.new_page(viewport={'width': 1360, 'height': 900})
            dsh_errors = []
            dsh_page.on('pageerror', lambda err: dsh_errors.append(str(err)))
            dsh_page.goto(self.host['url'].replace('00_template_select.html', '_select_dsh.html'))
            dsh_page.wait_for_function(
                "() => document.querySelector('#frame').contentWindow?.document?.documentElement?.dataset?.workbenchReady === 'true'"
            )
            frame = dsh_page.frame_locator('#frame')
            self.assertEqual(frame.locator('#templateSelectGrid .select-card').count(), 3)
            frame.locator('.select-card[data-family="chart"] input[type="checkbox"]').uncheck()
            frame.locator('#deckDispatch').click()
            dsh_page.wait_for_function("() => (window.__hostWrites || []).length > 0")
            writes = dsh_page.evaluate("() => window.__hostWrites")
            wakes = [c for c in dsh_page.evaluate("() => window.__hostCalls") if c['method'] == 'wake']
            self.assertEqual(writes[0]['selected'], ['cover', 'two_columns'])
            self.assertEqual(writes[0]['provenance']['transport'], 'postMessage')
            self.assertTrue(wakes and '版式选择已提交' in wakes[0]['payload']['text'])
            self.assertEqual(dsh_errors, [])
            dsh_page.close()
            browser.close()


@unittest.skipUnless(os.environ.get('PPT_BROWSER_TESTS') == '1' and os.environ.get('PPT_WORKBENCH_BROWSER_TESTS') == '1',
                     'set PPT_BROWSER_TESTS=1 PPT_WORKBENCH_BROWSER_TESTS=1 to run Playwright template tests')
class TemplateReviewAnnotationsBrowserTests(unittest.TestCase):
    """Seam 3: shared-shell template-review with spatial Annotation, auto-revise, stale guard, and dual hosts."""

    def setUp(self):
        from PIL import Image
        from project_state import write

        self.temp = Path(tempfile.mkdtemp(prefix='template-review-ann-'))
        self.root = self.temp / 'project'
        self.project = self.root / PROJECT
        pack = self.project / 'template_pack'
        (pack / 'primitives').mkdir(parents=True)
        (pack / 'anchors').mkdir(parents=True)
        (pack / 'tokens.css').write_text(':root { --bg: #ffffff; --ink: #111111; --accent: #2563eb; }\n', encoding='utf-8')
        (pack / 'SPEC.md').write_text('# Review Test Pack\n\n| Role | Token |\n|---|---|\n| Ink | `--ink` |\n', encoding='utf-8')
        (pack / 'skyline_shell.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="var(--bg)"/>'
            '<text x="120" y="140" font-size="44" fill="var(--ink)">全局页眉壳</text>'
            '</svg>',
            encoding='utf-8',
        )
        (pack / 'primitives' / 'p01_cover.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="var(--bg)"/>'
            '<rect x="120" y="120" width="900" height="240" fill="#EFF6FF"/>'
            '<text x="160" y="240" font-size="56" fill="var(--ink)">主封面标题</text>'
            '<line x1="160" y1="300" x2="880" y2="300" stroke="var(--accent)" stroke-width="6"/>'
            '</svg>',
            encoding='utf-8',
        )
        Image.new('RGB', (320, 180), 'white').save(pack / 'anchors' / 'p01_cover.png')
        write(self.project / 'template_profile.json', {'structural_extraction': {'assets': [], 'native_shapes': []}})
        write(self.project / 'template_asset_registry.json', {'reviewed_source_ids': []})
        template_review(self.root, surface_only=True)
        self.host = review_host.start_host(review_surface.surface_path(self.root, 'template'))

    def tearDown(self):
        try:
            review_host.stop_host(self.host)
        except ValueError:
            pass
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_spatial_annotations_auto_revise_pin_edit_stale_and_dsh_parity(self):
        from playwright.sync_api import sync_playwright

        layouts = read(self.project / 'template_review_snapshot.json')['layouts']
        target = 'primitives/p01_cover.svg'
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # 1) Stalled handshake: shell still renders canvas & rail immediately, then reports read-only
            stalled = browser.new_page(viewport={'width': 1360, 'height': 900})
            stalled.add_init_script('''
                Object.defineProperty(window, 'ReviewBridge', { configurable: true,
                  set(v) { if (v && v.connect) { v.connect = function () { return new Promise(function () {}); }; } this.__rb = v; },
                  get() { return this.__rb; } });
            ''')
            stalled.goto(self.host['url'])
            self.assertEqual(stalled.locator('#rail button[data-key]').count(), len(layouts))
            self.assertEqual(stalled.locator('#svgStageWrap svg').count(), 1)
            stalled.wait_for_function("document.querySelector('#bridgeState').textContent.includes('只读')", timeout=10000)
            self.assertTrue(stalled.locator('#localFallback').is_visible())
            stalled.close()

            # 2) Local HTTP host: annotate primitive canvas, edit pin, auto-upgrade to revise, submit + consume
            page = browser.new_page(viewport={'width': 1360, 'height': 900})
            errors = []
            page.on('pageerror', lambda err: errors.append(str(err)))
            page.goto(self.host['url'])
            page.wait_for_function("document.documentElement.dataset.workbenchReady === 'true'")
            page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")
            # Layout with no png (skyline_shell) must not trigger false missing-preview toast
            self.assertNotIn('这一页的预览还没生成', page.locator('#message').inner_text())

            page.locator(f'#rail button[data-key="{target}"]').click()
            page.wait_for_function("() => document.querySelector('#svgStageWrap text')?.textContent === '主封面标题'")

            # Enter annotation mode via M shortcut and draw box hitting text + line + rect
            page.keyboard.press('m')
            box = page.locator('#preview').bounding_box()
            page.mouse.move(box['x'] + box['width'] * 0.06, box['y'] + box['height'] * 0.08)
            page.mouse.down()
            page.mouse.move(box['x'] + box['width'] * 0.50, box['y'] + box['height'] * 0.34, steps=5)
            page.mouse.up()
            page.wait_for_selector('#regionDialog:not([hidden])')
            hit_text = page.locator('#regionHitInfo').inner_text()
            self.assertIn('主封面标题', hit_text)
            self.assertIn('线条', hit_text)
            page.locator('#regionNote').fill('主标题与横线间距过窄')
            page.locator('#regionSaveBtn').click()

            # Numbered pin appears, decision auto-upgrades pass -> revise, rail tag shows 返修
            self.assertEqual(page.locator('#regionOverlay .canvas-region-badge').count(), 1)
            self.assertEqual(page.locator('.annotation').count(), 1)
            self.assertTrue(page.locator('#btnDecisionRevise').evaluate("el => el.classList.contains('active')"))
            self.assertIn('返修', page.locator(f'#rail button[data-key="{target}"] .rail-tag').inner_text())

            # Click numbered pin to edit annotation text, Esc exits marking mode
            page.locator('#regionOverlay .canvas-region-badge').first.click()
            page.wait_for_selector('#regionDialog:not([hidden])')
            page.locator('#regionNote').fill('主标题下移 12px 避开横线')
            page.locator('#regionSaveBtn').click()
            self.assertIn('主标题下移 12px 避开横线', page.locator('.annotation').first.inner_text())
            page.keyboard.press('Escape')
            self.assertTrue(page.evaluate("() => marking === false"))

            # Submit batch feedback and verify template_feedback.json + consume()
            page.locator('#deckDispatch').click()
            page.locator('#submitBatchBtn').click()
            page.wait_for_function("() => !document.querySelector('#submitDialog').open")

            written = read(self.project / 'template_feedback.json')
            self.assertEqual(written['layouts'][target]['decision'], 'revise')
            self.assertEqual(written['layouts'][target]['annotations'][0]['text'], '主标题下移 12px 避开横线')
            consumed = template_feedback.consume(self.root)
            self.assertEqual(consumed['errors'], [])
            self.assertEqual(consumed['summary']['revision_layouts'], [target])
            self.assertEqual(consumed['summary']['annotated_layouts'], [target])
            self.assertEqual(consumed['summary']['annotation_count'], 1)
            page.close()

            # 3) Simulated DSH postMessage iframe host: read snapshot, approve_all + wake verified
            (self.root / '_tpl_dsh.html').write_text(PLUGIN_HARNESS, encoding='utf-8')
            dsh_page = browser.new_page(viewport={'width': 1360, 'height': 900})
            dsh_errors = []
            dsh_page.on('pageerror', lambda err: dsh_errors.append(str(err)))
            dsh_page.goto(self.host['url'].replace('00_template_review.html', '_tpl_dsh.html'))
            dsh_page.wait_for_function(
                "() => document.querySelector('#frame').contentWindow?.document?.documentElement?.dataset?.workbenchReady === 'true'"
            )
            frame = dsh_page.frame_locator('#frame')
            methods = dsh_page.evaluate("() => window.__hostCalls.map(c => c.method)")
            self.assertIn('read', methods)
            frame.locator('#deckDispatch').click()
            frame.locator('#templateNameInput').fill('测试品牌模板')
            frame.locator('#submitBatchBtn').click()
            dsh_page.wait_for_function("() => (window.__hostWrites || []).length > 0")
            writes = dsh_page.evaluate("() => window.__hostWrites")
            self.assertEqual(writes[0]['submission_action'], 'approve_all')
            self.assertEqual(writes[0]['template_name'], '测试品牌模板')
            self.assertIn('已在会话日志里核对', frame.locator('#message').inner_text())
            self.assertEqual(dsh_errors, [])
            dsh_page.close()

            # 4) Stale snapshot guard: regenerate template_review -> old copy warns & blocks write
            (self.root / '_stale_tpl.html').write_bytes((self.root / '00_template_review.html').read_bytes())
            template_review(self.root, surface_only=True)
            stale_page = browser.new_page(viewport={'width': 1360, 'height': 900})
            stale_page.goto(self.host['url'].replace('00_template_review.html', '_stale_tpl.html'))
            stale_page.wait_for_function("document.querySelector('#bridgeState').textContent.includes('已连接')")
            stale_page.wait_for_function("() => !document.querySelector('#staleNote').hidden", timeout=10000)
            self.assertTrue(stale_page.locator('#deckDispatch').is_disabled())
            stale_page.close()

            self.assertEqual(errors, [])
            browser.close()


if __name__ == '__main__':
    unittest.main()
