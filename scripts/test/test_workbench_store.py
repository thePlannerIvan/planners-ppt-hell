import concurrent.futures
import hashlib
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workbench_store as store


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.write('_internal/01_content/page_content.json', json.dumps({'pages': [
            {'page_key': 'p1', 'title': 'First', 'notes': 'original'},
            {'page_key': 'p2', 'title': 'Second', 'notes': ''}]}))
        self.write('_internal/00_project/page_manifest.json', json.dumps({'version': '5.0', 'route': 'slides'}))
        for key in ('p1', 'p2'):
            self.write(f'{store.VIEW}/{key}.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
                       '<text id="title" x="10" y="20">Original</text><rect id="box" width="10" height="10"/></svg>')
        store.ensure(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def save(self, edits=None, key='p1', **extra):
        current = store.get_page(self.root, key)
        command = {'op': 'save', 'operation_id': 'op_' + store.uuid.uuid4().hex,
                   'page_key': key, 'base_revision': current['revision'], 'author': 'human',
                   'edits': edits or [], **extra}
        return store.commit(self.root, command, browser=True)

    def candidate(self, text=None, key='p1', **extra):
        current = store.get_page(self.root, key)
        svg = current['svg'] if text is None else text
        path = self.write('candidate.svg', svg)
        # Frozen hrefs must be resolved at their original base, not a moved candidate.
        command = {'op': 'save', 'operation_id': 'model_' + store.uuid.uuid4().hex,
                   'page_key': key, 'base_revision': current['revision'], 'author': 'model',
                   'candidate': str(path), **extra}
        return store.commit(self.root, command)

    def add_page(self, key='p2', before=None):
        candidate = self.write('new-page.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text id="new-title" x="10" y="20">New page</text></svg>')
        current = store.ensure(self.root)
        command = {'op': 'add_page', 'operation_id': 'add_' + store.uuid.uuid4().hex,
                   'candidate': str(candidate), 'base_order': list(current['order']),
                   'page': {'page_key': key, 'title': 'New page', 'content': 'New page', 'mode': '读'}}
        if before: command['before_page_key'] = before
        return store.commit(self.root, command)

    def test_model_can_add_page_with_candidate_and_order(self):
        result = self.add_page('new', 'p2')
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['order'], ['p1', 'new', 'p2'])
        state = store.commit(self.root, {'op': 'state'})
        self.assertEqual(state['order'], ['p1', 'new', 'p2'])
        self.assertEqual(store.get_page(self.root, 'new')['revision'], result['revision'])

    def test_model_can_delete_page_but_not_last_page(self):
        self.add_page('new')
        result = store.commit(self.root, {'op': 'delete_page', 'operation_id': 'delete_' + store.uuid.uuid4().hex,
                                          'page_key': 'new', 'base_revision': store.get_page(self.root, 'new')['revision'], 'base_order': ['p1', 'p2', 'new']})
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['order'], ['p1', 'p2'])
        result = store.commit(self.root, {'op': 'delete_page', 'operation_id': 'delete_last_' + store.uuid.uuid4().hex,
                                          'page_key': 'p2', 'base_revision': store.get_page(self.root, 'p2')['revision'], 'base_order': ['p1', 'p2']})
        self.assertTrue(result['ok'], result)
        result = store.commit(self.root, {'op': 'delete_page', 'operation_id': 'delete_only_' + store.uuid.uuid4().hex,
                                          'page_key': 'p1', 'base_revision': store.get_page(self.root, 'p1')['revision'], 'base_order': ['p1']})
        self.assertEqual(result['code'], 'last_page')

    def test_page_collection_operations_require_current_order(self):
        result = self.add_page('new')
        self.assertTrue(result['ok'])
        candidate = self.write('new2.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text id="new-title" x="10" y="20">New page</text></svg>')
        result = store.commit(self.root, {'op': 'add_page', 'operation_id': 'add_conflict', 'candidate': str(candidate),
             'base_order': ['p2','p1'], 'page': {'page_key':'new2','title':'New2'}})
        self.assertEqual(result['code'], 'conflict')

    def test_human_save_survives_restart_without_feedback(self):
        old = store.get_page(self.root, 'p1')
        result = self.save([{'element_id': 'title', 'kind': 'text', 'value': '用户改字'}])
        self.assertTrue(result['saved'])
        self.assertIn('用户改字', store.get_page(self.root, 'p1')['svg'])
        self.assertIn('Original', (store.revision_dir(self.root, old['revision']) / 'page.svg').read_text())
        self.assertEqual(store.ensure(self.root)['tasks'], {})

    def test_text_nodes_preserve_nested_spans_and_tails(self):
        current = store.get_page(self.root, 'p1')
        self.assertTrue(self.candidate(current['svg'].replace('Original',
            'Before <tspan id="accent" fill="red">word<tspan id="nested" font-weight="700">bold</tspan> tail</tspan> after'))['ok'])
        result = self.save([{'element_id': 'title', 'kind': 'text_nodes', 'nodes': [
            {'element_id': 'title', 'slot': 'text', 'value': 'Changed '},
            {'element_id': 'accent', 'slot': 'text', 'value': 'term'},
            {'element_id': 'nested', 'slot': 'tail', 'value': ' kept tail'}]}])
        self.assertTrue(result['ok'], result)
        tree = ET.fromstring(store.get_page(self.root, 'p1')['svg'])
        accent = next(node for node in tree.iter() if node.get('id') == 'accent')
        self.assertEqual(accent.get('fill'), 'red')
        self.assertEqual(accent.text, 'term')
        nested = list(accent)[0]
        self.assertEqual(nested.get('font-weight'), '700')
        self.assertEqual(nested.tail, ' kept tail')
        self.assertEqual(accent.tail, ' after')
        saved = store.get_page(self.root, 'p1')
        self.assertEqual(self.candidate(saved['svg'].replace('term', 'lost'))['code'], 'human_edits_lost')
        self.assertTrue(self.save([{'element_id': 'nested', 'kind': 'text', 'value': 'Human later'}])['ok'])
        self.assertTrue(self.candidate()['ok'])

    def test_text_nodes_cannot_change_outside_the_target_text(self):
        result = self.save([{'element_id': 'title', 'kind': 'text_nodes', 'nodes': [
            {'element_id': 'box', 'slot': 'text', 'value': 'wrong'}]}])
        self.assertEqual(result['code'], 'invalid_edit')
        self.assertIn('Original', store.get_page(self.root, 'p1')['svg'])

    def test_old_model_candidate_cannot_overwrite(self):
        old = store.get_page(self.root, 'p1')
        path = self.write('candidate.svg', old['svg'])
        new = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Human'}])
        result = store.commit(self.root, {'op': 'save', 'operation_id': 'm_old', 'page_key': 'p1',
                                         'base_revision': old['revision'], 'author': 'model', 'candidate': str(path)})
        self.assertEqual(result['code'], 'conflict')
        self.assertEqual(store.get_page(self.root, 'p1')['revision'], new['revision'])
        self.assertTrue(Path(result['recovery']).is_file())

    def test_latest_candidate_still_cannot_drop_human_text(self):
        self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Human'}])
        current = store.get_page(self.root, 'p1')
        result = self.candidate(current['svg'].replace('Human', 'Dropped'))
        self.assertEqual(result['code'], 'human_edits_lost')
        self.assertEqual(result['elements'], ['title'])

    def test_explicit_human_rewrite_scope_authorizes_only_target(self):
        self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Human'},
                   {'element_id': 'box', 'kind': 'attributes', 'attributes': {'fill': 'red'}}])
        current = store.get_page(self.root, 'p1')
        task = store.commit(self.root, {'op': 'feedback', 'operation_id': 'f_rewrite', 'scope': 'page',
            'pages': {'p1': {'revision': current['revision'], 'feedback': 'Rewrite this title',
                             'rewrite_elements': ['title']}}}, browser=True)
        self.assertTrue(self.candidate(current['svg'].replace('Human', 'New'), task_id=task['task_id'])['ok'])
        current = store.get_page(self.root, 'p1')
        self.assertEqual(self.candidate(current['svg'].replace('fill="red"', 'fill="blue"'))['code'], 'human_edits_lost')

    def test_deleted_element_cannot_return(self):
        old = store.get_page(self.root, 'p1')['svg']
        self.save([{'element_id': 'box', 'kind': 'delete'}])
        self.assertEqual(self.candidate(old)['code'], 'human_edits_lost')

    def test_notes_do_not_claim_svg_edit_loss(self):
        self.save(notes='Human note')
        self.assertTrue(self.candidate()['ok'])
        self.assertEqual(store.get_page(self.root, 'p1')['notes'], 'Human note')

    def test_retry_is_same_revision_and_identity_reuse_rejected(self):
        current = store.get_page(self.root, 'p1')
        command = {'op': 'save', 'operation_id': 'retry_1', 'page_key': 'p1',
                   'base_revision': current['revision'], 'notes': 'note'}
        first = store.commit(self.root, command, True)
        self.assertEqual(first, store.commit(self.root, command, True))
        with self.assertRaises(store.StoreError):
            store.commit(self.root, {**command, 'notes': 'different'}, True)

    def test_concurrent_tabs_only_one_wins(self):
        revision = store.get_page(self.root, 'p1')['revision']
        def edit(index):
            return store.commit(self.root, {'op': 'save', 'operation_id': 'tab_' + str(index),
                'page_key': 'p1', 'base_revision': revision, 'notes': str(index)}, True)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            results = list(pool.map(edit, range(8)))
        self.assertEqual(sum(r['ok'] for r in results), 1)
        self.assertTrue(all(r['ok'] or r['code'] == 'conflict' for r in results))

    def test_other_page_is_independent(self):
        original = store.get_page(self.root, 'p2')['revision']
        self.save(notes='note')
        self.assertEqual(store.get_page(self.root, 'p2')['revision'], original)

    def test_same_feedback_new_operation_is_new_task(self):
        revision = store.get_page(self.root, 'p1')['revision']
        command = {'op': 'feedback', 'operation_id': 'feedback_1', 'scope': 'page',
                   'pages': {'p1': {'revision': revision, 'feedback': 'Again'}}}
        first = store.commit(self.root, command, True)
        self.assertEqual(first, store.commit(self.root, command, True))
        second = store.commit(self.root, {**command, 'operation_id': 'feedback_2'}, True)
        self.assertNotEqual(first['task_id'], second['task_id'])

    def test_model_reads_only_pending_tasks_not_resolved_history(self):
        revision = store.get_page(self.root, 'p1')['revision']
        task = store.commit(self.root, {'op': 'feedback', 'operation_id': 'feedback_history', 'scope': 'page',
            'pages': {'p1': {'revision': revision, 'feedback': 'Past opinion'}}}, True)
        resolved = store.commit(self.root, {'op': 'resolve', 'operation_id': 'resolve_history',
            'task_id': task['task_id'], 'results': {'p1': revision}, 'note': 'Handled'})
        self.assertTrue(resolved['ok'])
        self.assertNotIn(task['task_id'], store.commit(self.root, {'op': 'state'})['tasks'])
        self.assertIn(task['task_id'], store.commit(self.root, {'op': 'state'}, True)['tasks'])
        with self.assertRaisesRegex(store.StoreError, 'Only a pending task'):
            store.commit(self.root, {'op': 'task', 'task_id': task['task_id']})
        next_task = store.commit(self.root, {'op': 'feedback', 'operation_id': 'feedback_new', 'scope': 'page',
            'pages': {'p1': {'revision': revision, 'feedback': 'New opinion'}}}, True)
        active = store.commit(self.root, {'op': 'task', 'task_id': next_task['task_id']})['task']
        self.assertEqual(active['pages']['p1']['feedback'], 'New opinion')

    def test_task_carries_template_and_page_layout_reference(self):
        revision = store.get_page(self.root, 'p1')['revision']
        task = store.commit(self.root, {'op': 'feedback', 'operation_id': 'feedback_layout',
            'scope': 'deck', 'template_id': 'fixture-pack',
            'pages': {'p1': {'revision': revision, 'layout_id': 'p02_content'}}}, True)
        stored = store.commit(self.root, {'op': 'task', 'task_id': task['task_id']})['task']
        self.assertEqual(stored['template_id'], 'fixture-pack')
        self.assertEqual(stored['pages']['p1']['layout_id'], 'p02_content')

    def test_whole_template_request_may_have_no_pages(self):
        task = store.commit(self.root, {'op': 'feedback', 'operation_id': 'feedback_template_only',
            'scope': 'deck', 'template_id': 'fixture-pack', 'pages': {}}, True)
        self.assertTrue(task['ok'])
        self.assertEqual(store.commit(self.root, {'op': 'task', 'task_id': task['task_id']})['task']['pages'], {})
        resolved = store.commit(self.root, {'op': 'resolve', 'operation_id': 'resolve_template_only',
            'task_id': task['task_id'], 'results': {}, 'note': 'Applied the whole template; no page reworked'})
        self.assertTrue(resolved['ok'])
        empty = store.commit(self.root, {'op': 'feedback', 'operation_id': 'feedback_empty',
            'scope': 'deck', 'pages': {}}, True)
        self.assertFalse(empty['ok'])
        self.assertEqual(empty['code'], 'invalid_feedback')

    def test_model_save_records_layout_reference_and_human_cannot(self):
        result = self.candidate(layout_id='p02_content')
        self.assertTrue(result['ok'])
        self.assertEqual(store.get_page(self.root, 'p1')['layout_id'], 'p02_content')
        refused = self.save(layout_id='p02_content')
        self.assertFalse(refused['ok'])
        self.assertEqual(refused['code'], 'invalid_layout')
        invalid = self.candidate(layout_id='bad layout id')
        self.assertFalse(invalid['ok'])
        self.assertEqual(invalid['code'], 'invalid_layout')

    def test_restore_creates_new_revision(self):
        old = store.get_page(self.root, 'p1')['revision']
        new = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'New'}])
        restored = store.commit(self.root, {'op': 'restore', 'operation_id': 'restore_1',
            'page_key': 'p1', 'base_revision': new['revision'], 'revision': old}, True)
        self.assertTrue(restored['ok'])
        self.assertNotEqual(restored['revision'], old)
        self.assertIn('Original', store.get_page(self.root, 'p1')['svg'])

    def test_missing_view_rebuilt_and_external_write_preserved(self):
        path = self.root / store.VIEW / 'p1.svg'
        path.unlink()
        store.ensure(self.root)
        self.assertTrue(path.is_file())
        path.write_text('user external edit')
        with self.assertRaises(store.StoreError) as caught:
            store.ensure(self.root)
        self.assertEqual(caught.exception.code, 'external_write')
        self.assertEqual(path.read_text(), 'user external edit')

    def test_snapshot_stays_immutable_while_editing(self):
        snap = store.snapshot(self.root)
        path = Path(snap['root']) / snap['pages'][0]['svg']
        before = path.read_bytes()
        self.save([{'element_id': 'title', 'kind': 'text', 'value': 'New'}])
        self.assertEqual(path.read_bytes(), before)
        next_snap = store.snapshot(self.root)
        self.assertEqual(next_snap['content_binding'], 'changed_needs_check')
        self.assertEqual(next_snap['pages'][0]['content_delta'][0]['after'], 'New')

    def test_selected_snapshot_is_independent_of_live_pages(self):
        saved = store.snapshot(self.root)
        self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Later edit'}])
        loaded = store.load_snapshot(self.root, saved['path'])
        self.assertEqual(loaded['snapshot_id'], saved['snapshot_id'])
        self.assertNotIn('Later edit', (Path(loaded['root']) / loaded['pages'][0]['svg']).read_text())

    def test_selected_snapshot_mutation_is_rejected(self):
        saved = store.snapshot(self.root)
        path = Path(saved['root']) / saved['pages'][0]['svg']
        path.write_text('mutated')
        with self.assertRaises(store.StoreError) as caught:
            store.load_snapshot(self.root, saved['path'])
        self.assertEqual(caught.exception.code, 'damaged_snapshot')

    def test_late_render_cannot_replace_new_preview(self):
        old = store.get_page(self.root, 'p1')['revision']
        new = self.save(notes='new')['revision']
        first = self.write('new.png', 'new png')
        store.record_render(self.root, 'p1', new, first, 'test/1')
        old_png = self.write('old.png', 'old png')
        store.record_render(self.root, 'p1', old, old_png, 'test/1')
        self.assertEqual((self.root / '_internal/03_png_preview/pages/p1.png').read_text(), 'new png')

    def test_assets_are_pinned_across_same_name_replacement(self):
        self.write('pic.png', 'first bytes')
        current = store.get_page(self.root, 'p1')
        svg = current['svg'].replace('</svg>', '<image href="pic.png" width="10" height="10"/></svg>')
        added = self.candidate(svg)
        self.assertTrue(added['ok'])
        saved = store.get_page(self.root, 'p1')
        self.write('pic.png', 'changed bytes')
        snap = store.snapshot(self.root)
        asset = snap['pages'][0]['assets'][0]
        self.assertEqual((Path(snap['root']) / asset['path']).read_text(), 'first bytes')
        self.assertEqual(store.get_page(self.root, 'p1')['revision'], saved['revision'])

    def test_browser_cannot_supply_model_candidate(self):
        current = store.get_page(self.root, 'p1')
        result = store.commit(self.root, {'op': 'save', 'operation_id': 'malicious', 'page_key': 'p1',
            'base_revision': current['revision'], 'author': 'model', 'candidate': 'x.svg'}, True)
        self.assertEqual(result['code'], 'invalid_author')

    def test_checkout_keeps_assets_resolvable(self):
        self.write('pic.png', 'image bytes')
        current = store.get_page(self.root, 'p1')
        self.assertTrue(self.candidate(current['svg'].replace('</svg>', '<image href="pic.png"/></svg>'))['ok'])
        checkout = store.commit(self.root, {'op': 'checkout', 'operation_id': 'checkout_1', 'page_key': 'p1'})
        result = store.commit(self.root, {'op': 'save', 'operation_id': 'submit_1', 'page_key': 'p1',
            'base_revision': checkout['base_revision'], 'candidate': checkout['candidate'], 'author': 'model'})
        self.assertTrue(result['ok'])

    def test_crash_after_head_switch_rebuilds_view(self):
        current = store.get_page(self.root, 'p1')
        old_bytes = (self.root / store.VIEW / 'p1.svg').read_bytes()
        self.save(notes='new')
        (self.root / store.VIEW / 'p1.svg').write_bytes(old_bytes)
        store.ensure(self.root)
        self.assertNotEqual(store.get_page(self.root, 'p1')['revision'], current['revision'])

    def test_delete_conflicts_with_new_human_revision(self):
        old = store.get_page(self.root, 'p1')['revision']
        self.save([{'element_id':'title','kind':'text','value':'Keep human edit'}])
        result = store.commit(self.root, {'op':'delete_page','operation_id':'stale_delete',
            'page_key':'p1','base_revision':old,'base_order':['p1','p2']})
        self.assertFalse(result['ok'])
        self.assertIn('p1', store.ensure(self.root)['order'])

    def test_failed_save_does_not_claim_success(self):
        old = store.get_page(self.root, 'p1')['revision']
        result = self.save([{'element_id': 'missing', 'kind': 'text', 'value': 'Lost'}])
        self.assertFalse(result['ok'])
        self.assertEqual(store.get_page(self.root, 'p1')['revision'], old)

    def test_saved_assets_are_detected_if_mutated(self):
        self.write('pic.png', 'original')
        current = store.get_page(self.root, 'p1')
        saved = self.candidate(current['svg'].replace('</svg>', '<image href="pic.png"/></svg>'))
        record = store.get_page(self.root, 'p1')
        (store.revision_dir(self.root, saved['revision']) / record['assets'][0]['path']).write_text('tampered')
        with self.assertRaises(store.StoreError) as caught:
            store.snapshot(self.root)
        self.assertEqual(caught.exception.code, 'damaged_revision')

    def test_nested_svg_asset_dependencies_are_pinned(self):
        self.write('nested/pic.png', 'first nested image')
        self.write('nested/icon.svg', '<svg xmlns="http://www.w3.org/2000/svg"><image href="pic.png"/></svg>')
        current = store.get_page(self.root, 'p1')
        result = self.candidate(current['svg'].replace('</svg>', '<image href="nested/icon.svg"/></svg>'))
        self.assertTrue(result['ok'])
        self.write('nested/pic.png', 'second nested image')
        snap = store.snapshot(self.root)
        outer = snap['pages'][0]['assets'][0]
        self.assertEqual(len(outer['dependencies']), 1)
        parent = Path(snap['root']) / outer['path']
        image = next(n for n in ET.fromstring(parent.read_text()).iter() if n.tag.split('}')[-1] == 'image')
        self.assertEqual((parent.parent / image.get('href')).read_text(), 'first nested image')

    def test_nested_svg_image_cycles_are_rejected(self):
        self.write('loop.svg', '<svg xmlns="http://www.w3.org/2000/svg"><image href="loop.svg"/></svg>')
        current = store.get_page(self.root, 'p1')
        result = self.candidate(current['svg'].replace('</svg>', '<image href="loop.svg"/></svg>'))
        self.assertEqual(result['code'], 'cyclic_asset')


    # ── 2026-11-11：人改过的字，位置也归人 ──────────────────────────────

    def test_human_text_edit_pins_the_element_position(self):
        """人改过字之后，模型不能悄悄把它挪走（此前只锁文字，位置是自由的）。"""
        first = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Human copy'}])
        guard = store.revision_record(self.root, first['revision'])['protected']['title']
        self.assertEqual(guard['attributes'].get('x'), '10')
        self.assertEqual(guard['attributes'].get('y'), '20')
        current = store.get_page(self.root, 'p1')
        moved = current['svg'].replace('x="10" y="20"', 'x="80" y="60"')
        result = self.candidate(moved)
        self.assertEqual(result['code'], 'human_edits_lost', result)
        self.assertIn('title', result['elements'])
        self.assertEqual(result['guards']['title']['attributes']['x'], '10')

    def test_position_is_still_pinned_when_guard_predates_geometry(self):
        """老修订只记了文字、没记位置：按它现在的位置补上，不留「位置自由」的缺口。"""
        saved = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Legacy guard'}])
        record_path = store.revision_dir(self.root, saved['revision']) / 'revision.json'
        record = json.loads(record_path.read_text())
        record['protected']['title'].pop('attributes', None)
        record_path.write_text(json.dumps(record))
        current = store.get_page(self.root, 'p1')
        result = self.candidate(current['svg'].replace('x="10" y="20"', 'x="80" y="60"'))
        self.assertEqual(result['code'], 'human_edits_lost', result)
        self.assertIn('title', result['elements'])

    def test_human_edit_updates_the_copy_baseline(self):
        """人改的文案要进基线：轨道标题和 copy audit 不能继续挂着旧句子。"""
        self.write('_internal/01_content/page_content.json', json.dumps({'pages': [
            {'page_key': 'p1', 'title': 'First Original', 'content': 'Original'},
            {'page_key': 'p2', 'title': 'Second', 'content': ''}]}))
        result = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Human copy'}])
        self.assertTrue(result['ok'])
        content = json.loads((self.root / '_internal/01_content/page_content.json').read_text())
        entry = next(page for page in content['pages'] if page['page_key'] == 'p1')
        self.assertEqual(entry['title'], 'First Human copy')
        self.assertIn('Human copy', entry['content'])
        head = store.commit(self.root, {'op': 'state'})
        self.assertEqual(head['pages']['p1']['title'], 'First Human copy')

    def test_human_save_never_queues_background_render(self):
        quiet = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'no render'}])
        self.assertFalse(quiet['rendered'])
        loud = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'render please'}], render=True)
        self.assertFalse(loud['rendered'])
        self.assertFalse(hasattr(store, '_queue_render'))

    def test_get_returns_expanded_isolated_inline_svg_and_keeps_raw_revision(self):
        self.write('pic.png', 'png-bytes')
        current = store.get_page(self.root, 'p1')
        raw_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720">'
            '<style>:root { --accent: #ff5500; } .headline { fill: var(--accent); }</style>'
            '<defs><linearGradient id="grad"><stop offset="0" stop-color="#111"/></linearGradient></defs>'
            '<rect id="bg" width="1280" height="720" fill="url(#grad)"/>'
            '<text id="title" class="headline" x="40" y="80">Styled</text>'
            '<image id="hero" href="pic.png" x="40" y="120" width="200" height="100"/>'
            '</svg>'
        )
        saved = self.candidate(raw_svg)
        self.assertTrue(saved['ok'], saved)

        got = store.commit(self.root, {'op': 'get', 'page_key': 'p1'})
        self.assertTrue(got['ok'], got)
        self.assertIn('<style', got['svg'])
        self.assertIn('var(--accent)', got['svg'])
        self.assertIn('<style', (store.revision_dir(self.root, saved['revision']) / 'page.svg').read_text())

        inline = got['inline_svg']
        self.assertNotIn('<style', inline)
        self.assertNotIn('var(--accent)', inline)
        tree = ET.fromstring(inline)
        self.assertEqual(tree.get('data-review-page'), 'p1')
        self.assertEqual(tree.get('viewBox'), '0 0 1280 720')
        title = next(n for n in tree.iter() if n.get('data-orig-id') == 'title')
        self.assertEqual(title.get('id'), 'rvsvg_p1_title')
        self.assertEqual(title.get('data-review-id'), 'title')
        self.assertEqual(title.get('fill'), '#ff5500')
        bg = next(n for n in tree.iter() if n.get('data-orig-id') == 'bg')
        self.assertEqual(bg.get('fill'), 'url(#rvsvg_p1_grad)')
        hero = next(n for n in tree.iter() if n.get('data-orig-id') == 'hero')
        self.assertTrue(hero.get('data-project-rel', '').startswith(f'_internal/06_workbench/revisions/{saved["revision"]}/assets/'))
        self.assertEqual(len(hero.get('data-project-ver', '')), 12)

        # Historical revision get also includes inline_svg
        first_rev = got['history'][-1]['revision']
        hist_got = store.commit(self.root, {'op': 'get', 'page_key': 'p1', 'revision': first_rev})
        self.assertTrue(hist_got['ok'])
        self.assertIn('rvsvg_p1_title', hist_got['inline_svg'])

    def test_text_lines_add_and_remove_tspans_with_dy_step_and_guards(self):
        current = store.get_page(self.root, 'p1')
        svg = current['svg'].replace(
            '<text id="title" x="10" y="20" data-workbench-id="title">Original</text>',
            '<text id="title" x="24" y="40" font-size="20" data-workbench-id="title">'
            '<tspan id="l1" x="24" dy="0" fill="#222222">Line 1</tspan>'
            '<tspan id="l2" x="24" dy="30" fill="#222222">Line 2</tspan>'
            '</text>',
        )
        self.assertTrue(self.candidate(svg)['ok'])

        # 1. Add a 3rd line via kind='text_lines': clones last tspan inheriting x, fill, and dy="30"
        added = self.save([{'element_id': 'title', 'kind': 'text_lines', 'lines': ['Alpha', 'Beta', 'Gamma']}])
        self.assertTrue(added['ok'], added)
        tree = ET.fromstring(store.get_page(self.root, 'p1')['svg'])
        title = next(n for n in tree.iter() if n.get(store.ID_ATTR) == 'title')
        tspans = [c for c in title if c.tag.endswith('tspan')]
        self.assertEqual([t.text for t in tspans], ['Alpha', 'Beta', 'Gamma'])
        self.assertEqual(tspans[0].get(store.ID_ATTR), 'l1')
        self.assertEqual(tspans[1].get(store.ID_ATTR), 'l2')
        self.assertTrue(tspans[2].get(store.ID_ATTR))
        self.assertNotEqual(tspans[2].get(store.ID_ATTR), 'l2')
        self.assertIsNone(tspans[2].get('id'))
        self.assertEqual(tspans[2].get('x'), '24')
        self.assertEqual(tspans[2].get('dy'), '30')
        self.assertEqual(tspans[2].get('fill'), '#222222')

        # Model candidate dropping the 3rd line is blocked by human_edits_lost
        dropped_svg = store.get_page(self.root, 'p1')['svg'].replace('Gamma', 'Tampered')
        self.assertEqual(self.candidate(dropped_svg)['code'], 'human_edits_lost')

        # 2. Remove lines via kind='text' with optional lines array: truncates excess tspans safely
        trimmed = self.save([{'element_id': 'title', 'kind': 'text', 'lines': ['Only one'], 'value': 'Only one'}])
        self.assertTrue(trimmed['ok'], trimmed)
        tree2 = ET.fromstring(store.get_page(self.root, 'p1')['svg'])
        title2 = next(n for n in tree2.iter() if n.get(store.ID_ATTR) == 'title')
        tspans2 = [c for c in title2 if c.tag.endswith('tspan')]
        self.assertEqual([t.text for t in tspans2], ['Only one'])
        self.assertEqual(tspans2[0].get(store.ID_ATTR), 'l1')

        # 3. Adding lines when no positive dy exists falls back to font_size * 1.35 (20 * 1.35 = 27)
        expanded = self.save([{'element_id': 'title', 'kind': 'text_lines', 'lines': ['First', 'Second']}])
        self.assertTrue(expanded['ok'], expanded)
        tree3 = ET.fromstring(store.get_page(self.root, 'p1')['svg'])
        title3 = next(n for n in tree3.iter() if n.get(store.ID_ATTR) == 'title')
        tspans3 = [c for c in title3 if c.tag.endswith('tspan')]
        self.assertEqual([t.text for t in tspans3], ['First', 'Second'])
        self.assertEqual(tspans3[1].get('dy'), '27')
        self.assertEqual(tspans3[1].get('x'), '24')

    def test_image_edit_swaps_asset_freezes_bytes_and_validates_paths(self):
        self.write('old.png', 'old-image-bytes')
        self.write('_internal/05_review/uploads/new_photo.png', 'new-upload-bytes')
        self.write('_internal/00_project/source/assets/brand.jpg', 'source-jpg-bytes')
        self.write('_internal/05_review/uploads/notes.txt', 'not-an-image')
        self.write('_internal/01_content/secret.png', 'wrong-dir-bytes')
        self.write('root_pic.png', 'root-level-bytes')

        current = store.get_page(self.root, 'p1')
        svg = current['svg'].replace(
            '</svg>',
            '<image id="photo" xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="old.png" '
            'x="10" y="10" width="80" height="60" preserveAspectRatio="xMidYMid meet"/></svg>',
        )
        self.assertTrue(self.candidate(svg)['ok'])

        # Swap using upload asset_rel + slice mode
        swapped = self.save([{
            'element_id': 'photo',
            'kind': 'image',
            'asset_rel': '_internal/05_review/uploads/new_photo.png',
            'preserve_aspect_ratio': 'xMidYMid slice',
        }])
        self.assertTrue(swapped['ok'], swapped)
        self.assertIn('photo', swapped['changes']['image_elements'])

        # Frozen bytes are pinned in new revision; xlink:href is replaced with href
        page = store.get_page(self.root, 'p1')
        tree = ET.fromstring(page['svg'])
        photo = next(n for n in tree.iter() if n.get(store.ID_ATTR) == 'photo')
        self.assertIsNone(photo.get(store.XLINK))
        self.assertEqual(photo.get('preserveAspectRatio'), 'xMidYMid slice')
        self.assertTrue(photo.get('href', '').startswith('assets/'))
        frozen_file = store.revision_dir(self.root, swapped['revision']) / photo.get('href')
        self.assertEqual(frozen_file.read_bytes(), b'new-upload-bytes')

        # Overwriting the upload file does not alter frozen revision bytes
        self.write('_internal/05_review/uploads/new_photo.png', 'mutated-later')
        self.assertEqual(frozen_file.read_bytes(), b'new-upload-bytes')

        # Toggle preserve_aspect_ratio only + swap from source directory
        toggled = self.save([{'element_id': 'photo', 'kind': 'image', 'preserve_aspect_ratio': 'xMidYMid meet'}])
        self.assertTrue(toggled['ok'], toggled)
        tree2 = ET.fromstring(store.get_page(self.root, 'p1')['svg'])
        photo2 = next(n for n in tree2.iter() if n.get(store.ID_ATTR) == 'photo')
        self.assertEqual(photo2.get('preserveAspectRatio'), 'xMidYMid meet')

        from_source = self.save([{
            'element_id': 'photo',
            'kind': 'image',
            'asset_rel': '_internal/00_project/source/assets/brand.jpg',
        }])
        self.assertTrue(from_source['ok'], from_source)
        page3 = store.get_page(self.root, 'p1')
        photo3 = next(n for n in ET.fromstring(page3['svg']).iter() if n.get(store.ID_ATTR) == 'photo')
        self.assertEqual((store.revision_dir(self.root, from_source['revision']) / photo3.get('href')).read_bytes(),
                         b'source-jpg-bytes')

        # Reject invalid paths, extensions, missing files, invalid mode, and non-image elements
        for bad_edit in (
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': '../../etc/passwd'},
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': '/tmp/abs.png'},
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': '_internal/01_content/secret.png'},
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': 'root_pic.png'},
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': '_internal/05_review/uploads/notes.txt'},
            {'element_id': 'photo', 'kind': 'image', 'asset_rel': '_internal/05_review/uploads/missing.png'},
            {'element_id': 'photo', 'kind': 'image', 'preserve_aspect_ratio': 'none'},
            {'element_id': 'title', 'kind': 'image', 'asset_rel': '_internal/05_review/uploads/new_photo.png'},
        ):
            with self.subTest(bad_edit=bad_edit):
                res = self.save([bad_edit])
                self.assertFalse(res['ok'], res)

    def test_sync_human_copy_replaces_in_place_without_appending(self):
        self.write('_internal/01_content/page_content.json', json.dumps({'pages': [
            {'page_key': 'p1', 'title': 'Original', 'content': 'Header\nOriginal\nFooter'},
            {'page_key': 'p2', 'title': 'Second', 'content': ''}]}))
        first = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Revised copy'}])
        self.assertTrue(first['ok'], first)
        second = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Final copy'}])
        self.assertTrue(second['ok'], second)

        data = json.loads((self.root / '_internal/01_content/page_content.json').read_text())
        entry = next(page for page in data['pages'] if page['page_key'] == 'p1')
        self.assertEqual(entry['title'], 'Final copy')
        self.assertEqual(entry['content'], 'Header\nFinal copy\nFooter')
        self.assertNotIn('Original', entry['content'])
        self.assertNotIn('Revised copy', entry['content'])

        # If neither old nor new exists in content, append new cleanly
        self.write('_internal/01_content/page_content.json', json.dumps({'pages': [
            {'page_key': 'p1', 'title': 'Final copy', 'content': 'Unrelated baseline'},
            {'page_key': 'p2', 'title': 'Second', 'content': ''}]}))
        third = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Brand new line'}])
        self.assertTrue(third['ok'], third)
        data2 = json.loads((self.root / '_internal/01_content/page_content.json').read_text())
        entry2 = next(page for page in data2['pages'] if page['page_key'] == 'p1')
        self.assertEqual(entry2['content'], 'Unrelated baseline\nBrand new line')

        # If old is absent but new is already present, do not duplicate
        fourth = self.save([{'element_id': 'title', 'kind': 'text', 'value': 'Brand new line'}])
        self.assertTrue(fourth['ok'], fourth)
        data3 = json.loads((self.root / '_internal/01_content/page_content.json').read_text())
        entry3 = next(page for page in data3['pages'] if page['page_key'] == 'p1')
        self.assertEqual(entry3['content'], 'Unrelated baseline\nBrand new line')

    def _run_cli(self, args, stdin=None):
        import subprocess
        script = Path(__file__).resolve().parents[1] / 'workbench_store.py'
        proc = subprocess.run(
            [sys.executable, str(script), *args],
            input=stdin,
            capture_output=True,
            text=True,
        )
        return proc.returncode, json.loads(proc.stdout)

    def test_parameterized_cli_subcommands_and_command_json_compatibility(self):
        # Legacy --state and --command-json remain 100% compatible
        rc, st_legacy = self._run_cli(['--root', str(self.root), '--state'])
        self.assertEqual(rc, 0)
        rc, st_sub = self._run_cli(['--root', str(self.root), 'state'])
        self.assertEqual(rc, 0)
        self.assertEqual(st_sub['order'], st_legacy['order'])

        # --root works after subcommand too; get returns inline_svg
        rc, got = self._run_cli(['get', '--root', str(self.root), '--page', 'p1'])
        self.assertEqual(rc, 0)
        self.assertTrue(got['ok'])
        self.assertIn('inline_svg', got)
        self.assertIn('rvsvg_p1_title', got['inline_svg'])

        # checkout -> edit -> save with auto operation_id & auto base_revision
        rc, checked = self._run_cli(['--root', str(self.root), 'checkout', '--page', 'p1'])
        self.assertEqual(rc, 0)
        self.assertTrue(checked['ok'])
        cand = Path(checked['candidate'])
        cand.write_text(cand.read_text().replace('Original', 'CLI Edited'), encoding='utf-8')

        rc, saved = self._run_cli([
            '--root', str(self.root), 'save', '--page', 'p1', '--file', str(cand),
            '--notes', 'cli notes', '--layout-id', 'p02_content',
        ])
        self.assertEqual(rc, 0, saved)
        self.assertTrue(saved['ok'])
        self.assertTrue(saved['operation_id'])
        self.assertEqual(store.get_page(self.root, 'p1')['layout_id'], 'p02_content')
        self.assertEqual(store.get_page(self.root, 'p1')['notes'], 'cli notes')

        # Explicit stale --base-revision still triggers CAS conflict
        rc_conflict, conflict = self._run_cli([
            '--root', str(self.root), 'save', '--page', 'p1', '--file', str(cand),
            '--base-revision', checked['base_revision'],
        ])
        self.assertEqual(rc_conflict, 1)
        self.assertEqual(conflict['code'], 'conflict')

        # get --revision retrieves historical revision with inline_svg
        rc, hist_got = self._run_cli([
            '--root', str(self.root), 'get', '--page', 'p1', '--revision', checked['base_revision'],
        ])
        self.assertEqual(rc, 0)
        self.assertIn('Original', hist_got['inline_svg'])

        # add-page and delete-page with auto base_order / base_revision
        new_svg = self.write('cli-new.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><text id="t">Added</text></svg>')
        rc, added = self._run_cli([
            '--root', str(self.root), 'add-page', '--page', 'p_cli', '--file', str(new_svg),
            '--before', 'p2', '--title', 'CLI Page', '--content', 'CLI Body', '--mode', '读',
        ])
        self.assertEqual(rc, 0, added)
        self.assertEqual(added['order'], ['p1', 'p_cli', 'p2'])

        rc, deleted = self._run_cli(['--root', str(self.root), 'delete-page', '--page', 'p_cli'])
        self.assertEqual(rc, 0, deleted)
        self.assertEqual(deleted['order'], ['p1', 'p2'])

        # Legacy --command-json --browser feedback -> CLI resolve
        rev_p1 = store.get_page(self.root, 'p1')['revision']
        fb_cmd = json.dumps({
            'op': 'feedback', 'operation_id': 'cli_fb_1', 'scope': 'page',
            'pages': {'p1': {'revision': rev_p1, 'feedback': 'Please polish'}},
        })
        rc, fb = self._run_cli(['--root', str(self.root), '--command-json', '--browser'], stdin=fb_cmd)
        self.assertEqual(rc, 0, fb)
        rc, resolved = self._run_cli([
            '--root', str(self.root), 'resolve', '--task-id', fb['task_id'],
            '--result', f'p1={rev_p1}', '--note', 'Polished via CLI',
        ])
        self.assertEqual(rc, 0, resolved)
        self.assertEqual(resolved['status'], 'resolved')


if __name__ == '__main__':
    unittest.main()
