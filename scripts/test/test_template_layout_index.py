"""模板版式索引：统一读取 v2 Template Pack 为「可选版式」形状。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from template import layout_index  # noqa: E402

LIBRARY = SCRIPTS.parent / 'assets' / 'template_library'


class LayoutIndexTests(unittest.TestCase):
    def test_four_piece_layouts_come_from_primitives_and_named_previews(self):
        agency = LIBRARY / 'agency-social-proposal'
        layouts = layout_index.pack_layouts(agency)
        self.assertEqual(len(layouts), 6)
        first = layouts[0]
        self.assertEqual(first['layout_id'], 'p01_cover')
        self.assertEqual(first['name'], '扉页与篇章封面')
        self.assertEqual(first['family'], 'cover')
        self.assertTrue(first['use_for'])
        self.assertEqual(first['preview'], 'previews/pages/p01_cover.png')
        self.assertEqual(first['primitive'], 'primitives/p01_cover.svg')
        self.assertTrue((agency / first['preview']).is_file())

        consulting = LIBRARY / 'consulting-product-strategy'
        consulting_layouts = layout_index.pack_layouts(consulting)
        self.assertEqual(len(consulting_layouts), 6)
        self.assertEqual(consulting_layouts[0]['layout_id'], 'p01_cover')
        self.assertEqual(consulting_layouts[0]['name'], '战略报告封面')
        self.assertTrue((consulting / consulting_layouts[1]['preview']).is_file())

    def test_dark_titanium_previews_fall_back_to_previews_root(self):
        pack = LIBRARY / 'dark-titanium-cockpit'
        layouts = layout_index.pack_layouts(pack)
        primitives = json.loads((pack / 'manifest.json').read_text())['four_piece_contract']['primitives']
        self.assertEqual(len(layouts), len(primitives))
        self.assertEqual(layouts[0]['preview'], 'previews/p01_master_brutalist_cover.png')

    def test_name_is_readable_without_inventing_a_chinese_one(self):
        self.assertEqual(layout_index.layout_name('p02_monumental_16_9_cover'), 'Monumental 16:9 Cover')
        self.assertEqual(layout_index.layout_name('cover_dark'), 'Cover Dark')
        self.assertEqual(layout_index.layout_name('p06_chapter_divider'), 'Chapter Divider')

    def test_declared_layouts_json_is_preferred_over_primitives(self):
        with tempfile.TemporaryDirectory() as temp:
            pack = Path(temp) / 'pack'
            (pack / 'previews' / 'pages').mkdir(parents=True)
            (pack / 'primitives').mkdir()
            Image.new('RGB', (320, 180), 'white').save(pack / 'previews' / 'pages' / 'cover.png')
            (pack / 'primitives' / 'p01_cover.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"/>', encoding='utf-8')
            (pack / 'layouts.json').write_text(json.dumps({'schema': 'planner.template-layouts.v1', 'layouts': [
                {'layout_id': 'cover', 'name': '封面', 'family': 'cover', 'use_for': '封面', 'usage': 3,
                 'preview': 'previews/pages/cover.png', 'primitive': 'primitives/p01_cover.svg', 'slots': []},
                {'layout_id': 'one_column', 'name': '单栏', 'family': 'one_column', 'usage': 2,
                 'preview': 'previews/pages/one_column.png', 'primitive': 'primitives/p02_one_column.svg', 'slots': []},
            ]}), encoding='utf-8')
            layouts = layout_index.pack_layouts(pack)
            self.assertEqual([item['layout_id'] for item in layouts], ['cover', 'one_column'])
            self.assertEqual(layouts[0]['name'], '封面')
            self.assertEqual(layouts[0]['preview'], 'previews/pages/cover.png')
            self.assertEqual(layouts[0]['primitive'], 'primitives/p01_cover.svg')
            self.assertTrue(layouts[0]['available'])
            self.assertEqual(layouts[1]['primitive'], '')
            self.assertFalse(layouts[1]['available'])

    def test_unknown_pack_is_empty_not_an_error(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(layout_index.pack_format(temp), '')
            self.assertEqual(layout_index.pack_layouts(temp), [])


if __name__ == '__main__':
    unittest.main()
