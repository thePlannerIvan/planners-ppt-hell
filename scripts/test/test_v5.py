"""v5/v6 core state & review snapshot regressions."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'orchestrate'))
from canvas_frame import FRAME_H_INT, FRAME_VIEWBOX, FRAME_W_INT
from project_state import (CONTENT, PNG, PROJECT, REVIEW, SVG, TEMPLATE_REVIEW_SNAPSHOT,
                           VALIDATION, content, digest,
                           images, manifest, read, review_current, review_snapshot,
                           sha, sync, template_version, versions, write)
from ppt_pipeline import make_review
from validate_svg_layout import validate_file
S=Path(__file__).resolve().parents[1]

class V5Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'project'
        src=Path(self.tmp.name)/'source.md';src.write_text('# Demo\nEvidence 42% with qualification.\n')
        subprocess.run([sys.executable,str(S/'init_svg_project.py'),str(self.root),'--source',str(src)],check=True,capture_output=True)
        write(self.root/CONTENT,{'project':'Test','pages':[{'page_key':k,'title':k,'content':'42% with qualification','source_assets':[]} for k in ['alpha','omega']]})
        sync(self.root)
        for k in ['alpha','omega']:self.svg(k)
        self.seal()
    def tearDown(self):self.tmp.cleanup()
    def svg(self,k,text='Evidence'):
        (self.root/SVG/(k+'.svg')).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{FRAME_W_INT}" height="{FRAME_H_INT}" viewBox="{FRAME_VIEWBOX}"><rect width="{FRAME_W_INT}" height="{FRAME_H_INT}" fill="#FFFFFF"/><text x="120" y="180" font-size="48" font-family="Arial" fill="#111111">'+text+'</text></svg>')
    def seal(self):
        for k,v in versions(self.root).items():
            png=self.root/PNG/(k+'.png');png.parent.mkdir(parents=True,exist_ok=True);Image.new('RGB',(192,108),'white').save(png)
            rec={'version':v,'errors':0,'png_sha256':sha(png),'validator':{}}
            write(self.root/VALIDATION/(k+'.json'),rec)
    def payload(self):
        snap=make_review(self.root)
        return {'review_id':snap['review_id'],'pages':{k:{'decision':'approved','feedback':'','annotations':[],'assets':[]} for k in snap['versions']},'overall_feedback':''}

    def review_data(self):
        """把审阅页里那份 `const data={…}` 读出来——页面看到的就是它。"""
        page=(self.root/'02_visual_review.html').read_text(encoding='utf-8')
        match=re.search(r'const data=(\{.*?\});\n',page,re.S)
        self.assertIsNotNone(match,'审阅页里应有 const data={…}')
        return json.loads(match.group(1))
    def page_data(self,key):
        return next(item for item in self.review_data()['pages'] if item['key']==key)
    def test_no_layout_or_batch_gate(self):
        m=manifest(self.root);self.assertNotIn('batch_size',m);self.assertFalse((self.root/'_internal/01_layout_plan').exists());self.assertTrue(make_review(self.root)['review_id'])
    def test_stable_ids_reorder_without_renumber(self):
        c=content(self.root);c['pages'].reverse();write(self.root/CONTENT,c);self.assertEqual(sync(self.root)['pages'][0]['page_key'],'omega')
    def test_old_projects_rejected_explicitly(self):
        m=manifest(self.root);m['version']='4.0';write(self.root/PROJECT/'page_manifest.json',m)
        with self.assertRaisesRegex(ValueError,'older workflow'):manifest(self.root)
    def test_metadata_not_required_for_editable_svg(self):
        r=validate_file(self.root/SVG/'alpha.svg');self.assertFalse(any('METADATA' in x['code'] or 'LAYOUT' in x['code'] for x in r['issues']))
    def test_template_review_must_have_seen_the_current_version(self):
        from template_feedback import stale_reason as template_review_stale_error
        page=self.root/'00_template_review.html';page.write_text('<html>r1</html>',encoding='utf-8')
        write(self.root/PROJECT/TEMPLATE_REVIEW_SNAPSHOT,
              {'review_id':'r1','template_version':template_version(self.root),'html_sha256':sha(page),'layouts':['content_base']})
        self.assertEqual(template_review_stale_error(self.root,{'review_id':'r1'}),'')
        self.assertIn('stale',template_review_stale_error(self.root,{'review_id':'r0'}))
        page.write_text('<html>r2</html>',encoding='utf-8')
        self.assertIn('stale',template_review_stale_error(self.root,{'review_id':'r1'}))
        (self.root/PROJECT/TEMPLATE_REVIEW_SNAPSHOT).unlink()
        self.assertIn('stale',template_review_stale_error(self.root,{'review_id':'r1'}))
    def test_source_rewrite_alone_does_not_move_page_versions(self):
        """Source-copy changes do not invalidate otherwise unchanged page render evidence."""
        before=versions(self.root)
        records={key:read(self.root/VALIDATION/(key+'.json')) for key in before}
        (self.root/PROJECT/'source/source.md').write_text('材料副本被整份重写')
        self.assertEqual(before,versions(self.root),'单页版本不该被材料副本牵连')
        self.assertEqual(records,{key:read(self.root/VALIDATION/(key+'.json')) for key in before})
    def test_one_page_edit_moves_only_that_page_version(self):
        before=versions(self.root)
        c=content(self.root);c['pages'][0]['notes']='只改这一页的讲述'
        write(self.root/CONTENT,c)
        after=versions(self.root)
        self.assertNotEqual(before['alpha'],after['alpha'])
        self.assertEqual(before['omega'],after['omega'])
    def test_source_assets_must_be_accounted_for(self):
        write(self.root/PROJECT/'source/source_assets.json',{'assets':[{'asset_id':'asset_001'}]})
        with self.assertRaisesRegex(ValueError,'not accounted'):content(self.root)
    def test_review_page_is_regenerated_when_the_review_template_changes(self):
        """审阅页模板升级之后，已经生成过的页面要重出。"""
        from generate_review_html import template_fingerprint
        first=make_review(self.root)
        self.assertEqual(review_snapshot(self.root)['template_sha256'],template_fingerprint())
        self.assertEqual(make_review(self.root)['review_id'],first['review_id'],'模板没变就不重出（幂等）')
        snapshot=read(self.root/REVIEW/'snapshot.json');snapshot.pop('template_sha256')
        write(self.root/REVIEW/'snapshot.json',snapshot)
        self.assertNotEqual(make_review(self.root)['review_id'],first['review_id'],'模板换了就必须重出')
        self.assertEqual(review_snapshot(self.root)['template_sha256'],template_fingerprint())
    def test_missing_image_and_stretch_rejected(self):
        svg=self.root/SVG/'alpha.svg';svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><image href="missing.png"/></svg>')
        with self.assertRaisesRegex(ValueError,'Missing image'):images(self.root,svg)
    def test_page_content_may_be_empty_for_a_text_free_screen(self):
        """一屏可以只有画面：`content` 允许为空，页面的名字（title）仍然必填。"""
        write(self.root/CONTENT,{'project':'Test','pages':[
            {'page_key':'alpha','title':'纯画面页','content':'','source_assets':[]},
            {'page_key':'omega','title':'有字页','content':'42% with qualification','source_assets':[]}]})
        self.assertEqual(content(self.root)['pages'][0]['content'],'')
        self.assertEqual([p['page_key'] for p in sync(self.root)['pages']],['alpha','omega'])
        broken=read(self.root/CONTENT);broken['pages'][0]['title']='   ';write(self.root/CONTENT,broken)
        with self.assertRaisesRegex(ValueError,'title required'):content(self.root)
    def test_empty_page_defect_is_neither_text_nor_image(self):
        """空页判据是「既无文字也无图」，不是元素计数。"""
        head=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{FRAME_W_INT}" height="{FRAME_H_INT}" '
              f'viewBox="{FRAME_VIEWBOX}">')
        def report(body):
            (self.root/SVG/'probe.svg').write_text(head+body+'</svg>',encoding='utf-8')
            return validate_file(self.root/SVG/'probe.svg')
        def codes(r):return [i['code'] for i in r['issues']]
        blank=report('')
        self.assertIn('EMPTY_SLIDE',codes(blank))
        self.assertEqual([i['severity'] for i in blank['issues'] if i['code']=='EMPTY_SLIDE'],['warning'])
        self.assertEqual(blank['summary']['errors'],0)
        Image.new('RGB',(40,20),'white').save(self.root/SVG/'pic.png')
        picture=report('<image href="pic.png" x="0" y="0" width="1920" height="1080" preserveAspectRatio="xMidYMid slice"/>')
        self.assertNotIn('EMPTY_SLIDE',codes(picture))
        title=report('<text x="120" y="180" font-size="48" font-family="Arial" fill="#111111">Title</text>')
        self.assertNotIn('EMPTY_SLIDE',codes(title))
    def test_check_cache_evidence_token_changes_on_new_version(self):
        old=read(self.root/VALIDATION/'alpha.json');self.svg('alpha','New');self.seal();self.assertNotEqual(digest(old),digest(read(self.root/VALIDATION/'alpha.json')))

    def test_review_current_does_not_require_inspected_records(self):
        """工作台新鲜度判定不再强检已退役的 inspected 看图打卡记录（也不会因缺失 PNG 抛错）。"""
        inspections_file=self.root/VALIDATION/'inspections.json'
        if inspections_file.exists():
            inspections_file.unlink()
        make_review(self.root)
        self.assertTrue(review_current(self.root))
        for png in (self.root/PNG).glob('*.png'):
            png.unlink()
        make_review(self.root)
        self.assertTrue(review_current(self.root))

if __name__=='__main__':unittest.main()
