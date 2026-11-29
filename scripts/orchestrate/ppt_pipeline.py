#!/usr/bin/env python3
"""Persistent SVG workbench: technical checks, review surface, snapshot exports."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import review_surface
from validate_svg_layout import validator_fingerprint
from copy_audit import audit_copy
from canvas_frame import frame_from_manifest
from lib.svg_inline_view import inline_svg_document
from workbench_store import ensure, get_page, snapshot, record_render, load_snapshot
from project_state import (PROJECT, PNG, VALIDATION, content, design_observations_deck, digest,
                           event, manifest, page_version, read, rendered,
                           review_current, review_snapshot, sha, sync, write)
SCRIPTS=Path(__file__).resolve().parents[1]
OUTPUT='_internal/06_ppt_output'

def run(*args, env=None):
    p=subprocess.run([sys.executable,*map(str,args)],capture_output=True,text=True,env=env)
    if p.returncode: raise ValueError(p.stderr.strip() or p.stdout.strip() or 'Command failed')
    return p.stdout

def validator_argv(root, m, key, mode, report=None, source=None):
    """检查画面的调用参数。与 check 用的是同一个校验器、同一套几何算法。"""
    if source:
        svg=Path(source)
    else:
        page=get_page(root,key)
        if not page['revision']: raise ValueError('Page has no saved SVG: '+key)
        svg=Path(page['svg_path'])
    argv=[sys.executable,str(SCRIPTS/'validate_svg_layout.py'),str(svg.parent),'--file',str(svg),
          '--page-mode',mode]
    frame=frame_from_manifest(m)
    argv+=['--width',str(frame.width),'--height',str(frame.height)]
    if report: argv+=['--output',str(report)]
    return argv

def layout_check(root, keys, export_snapshot=None):
    """检查画面，跑在导出时：转换之前逐页拦下「转成 PPT 会坏」的东西。

    它和转换 PPT 共用同一套坐标模型（validate_svg_layout 从 native_svg_to_ppt 取），
    所以两边不会再说出不同的答案。
    """
    if export_snapshot:
        # Snapshot SVG/assets are intrinsic inputs; a live template registry is not frozen evidence.
        m={'canvas':export_snapshot.get('canvas')};pages={p['page_key']:p.get('input',{}) for p in export_snapshot['pages']}
    else:
        m=manifest(root);pages={p['page_key']:p for p in content(root)['pages']}
    problems=[]
    frozen={p['page_key']:p for p in export_snapshot['pages']} if export_snapshot else {}
    for k in keys:
        source=Path(export_snapshot['root'])/frozen[k]['svg'] if export_snapshot else None
        result=subprocess.run(validator_argv(root,m,k,pages[k].get('mode') or '读',source=source),capture_output=True,text=True)
        try: data=json.loads(result.stdout or '{}')
        except json.JSONDecodeError: data={}
        summary=data.get('summary')
        if summary is None:
            problems.append({'page':k,'error':(result.stderr or result.stdout or 'validator produced no report').strip()[:400]})
            continue
        if result.returncode and not summary.get('errors'):
            problems.append({'page':k,'error':(result.stderr or 'validator failed without a successful report').strip()[:400]})
            continue
        if summary.get('errors'):
            issues=[i for r in data.get('reports',[]) for i in r.get('issues',[]) if i.get('severity')=='error']
            problems.append({'page':k,'errors':summary['errors'],'issues':issues})
    return problems

def selected_pages(pages, keys):
    selected = keys or [p['page_key'] for p in pages]
    unknown = set(selected) - {p['page_key'] for p in pages}
    if unknown:
        raise ValueError('Unknown page key: ' + ', '.join(sorted(unknown)) +
                         '. Use space-separated keys: check --pages p24 p29 p32; omit --pages for all pages.')
    return selected


def check_summary(result):
    rows = []
    for page in result['pages']:
        codes = {i['code'] for report in page.get('issues', {}).get('reports', [])
                 for i in report.get('issues', []) if i.get('severity') in {'error', 'warning'}}
        audit = page.get('copy_audit', {})
        codes.update(i['code'] for i in audit.get('issues', []))
        if audit.get('status') == 'unchecked':
            codes.add('COPY_UNCHECKED')
        row = {k: page[k] for k in ('page', 'render_token', 'png', 'error') if k in page}
        if row.get('error'):
            lines=row['error'].strip().splitlines()
            detail=next((line for line in lines if re.search(r'\b\w*(?:Error|Exception):',line)),lines[-1] if lines else '')
            row['error']=detail[:400]
        row.update(status=page.get('validation_status', page['status']),
                   cached=page.get('status') == 'unchanged', issue_codes=sorted(codes),
                   copy_status=audit.get('status', 'unchecked'))
        rows.append(row)
    return {'route': result['route'], 'pages': rows}


def check(root, keys):
    m=sync(root)
    ensure(root)
    document=content(root); pages=document['pages']; selected=selected_pages(pages,keys)
    checker=validator_fingerprint(SCRIPTS)
    results=[]
    for p in pages:
        k=p['page_key']
        if k not in selected: continue
        try:
            v=page_version(root,p)
            cached=read(root/VALIDATION/(k+'.json'),{})
            if (rendered(root,k,v) and cached.get('checker_sha256')==checker and frame_from_manifest(cached) == frame_from_manifest(m)):
                rec=read(root/VALIDATION/(k+'.json'),{})
                results.append({'page':k,'status':'unchanged','validation_status':'fix' if rec.get('errors',1) else 'pass',
                                'render_token':digest(rec),'png':str(root/PNG/(k+'.png')),
                                'issues':rec.get('validator',{})}); continue
            page=get_page(root,k)
            svg=Path(page['svg_path'])
            # Both validator and renderer read this immutable revision, never the live view.
            from render_svg_png import PLAYWRIGHT_SNIPPET
            png=root/PNG/(k+'.png')
            with tempfile.TemporaryDirectory(prefix='ppt-render-') as temporary:
                temp=Path(temporary);report=temp/'validator.json'
                argv=validator_argv(root,m,k,p.get('mode') or '读',report=report,source=svg)
                val=subprocess.run(argv,capture_output=True,text=True)
                data=read(report,{})
                run('-c',PLAYWRIGHT_SNIPPET,temp,svg)
                rendered_png=temp/(svg.stem+'.png')
                provenance=record_render(root,k,page['revision'],rendered_png,
                                         'render_svg_png.py:sha256:'+sha(SCRIPTS/'render_svg_png.py'))
                if page_version(root,p)!=v:
                    raise ValueError('Page changed during rendering; old render archived, rerun check')
                write(root/VALIDATION/(k+'-validator.json'),data)
            rec={'version':v,'checker_sha256':checker,'errors':data.get('summary',{}).get('errors',1) if not val.returncode else max(1,data.get('summary',{}).get('errors',1)),
                'png_sha256':provenance['png_sha256'],'validator':data,
                'revision':page['revision'],'renderer':provenance['renderer'],'canvas':frame_from_manifest(m).as_dict()}
            write(root/VALIDATION/(k+'.json'),rec)
            results.append({'page':k,'status':'pass' if rec['errors']==0 else 'fix','render_token':digest(rec),'png':str(png),'issues':data})
        except (ValueError,OSError,ET.ParseError) as e: results.append({'page':k,'status':'blocked','error':str(e)})
    # Read-only measurements for the model's own design self-check. Facts, never pass/fail.
    obs=design_observations_deck(root,[r['page'] for r in results if r.get('page')])
    for r in results:
        if r.get('page') in obs: r['design']=obs[r['page']]
        if r['status']!='blocked':
            page=next(p for p in pages if p['page_key']==r['page'])
            r['copy_audit']=audit_copy(root,document,page,get_page(root,r['page'])['svg_path'])
    event(root,'check',pages=selected)
    return {'route':'slides','pages':results}


def make_review(root):
    """出审阅页。**页面模板升级也算"这一版页面该重出"** —— 理由见 `template_fingerprint`。

    `review_current` 只比"磁盘上的页面 vs 快照"，而页面与快照是一起写下的：模板换了以后
    两者照样互相印证，只看它就会把一版旧页面当成最新的（2026-10-06 真人报的右栏问题就是
    这样卡住的：模板改了，项目里的页面还是旧的）。所以再审模板与令牌表的指纹。
    """
    sync(root); ensure(root)
    from generate_review_html import gallery_fingerprint, generate, template_fingerprint
    snapshot=review_snapshot(root)
    if (review_current(root) and snapshot.get('template_sha256')==template_fingerprint()
            and snapshot.get('gallery_sha256')==gallery_fingerprint(root)):
        return snapshot
    return generate(root)

def template_review(root, port=0, surface_only=False):
    """模板审阅：生成审阅页与 surface，然后交给公共件的宿主（与 `review_open` 同一套两种模式）。"""
    run(SCRIPTS/'generate_template_review_html.py', root)
    face=review_surface.describe('template')
    if surface_only:
        surface=review_surface.write_surface(root,'template')
        review_surface.validate_surface(root,'template')
        return {'status':'surface_ready','face':'template','surface':str(surface.resolve()),
                'entry':str((root/face['entry']).resolve()),
                'feedback_path':str(review_surface.feedback_path(root,'template').resolve()),
                'host_started':False,
                'next_action_zh':'把 surface 的绝对路径交给宿主的 review_open 工具（有插件时）；'
                                 '没有那个工具就重跑 template-review（不带 --surface-only）起本地宿主。'}
    info=review_surface.open_review(root,port=port,name='template')
    return {'status':'awaiting_user','face':'template','url':info['url'],'pid':info['pid'],
            'started':info['started'],'reused':info['reused'],'opened':info.get('opened',False),
            'surface':info['surface'],'entry':info['entry'],'feedback_path':info['feedback_path'],
            'wake_log':info['wake_log'],'host_state':str(review_surface.host_state_path(root,'template')),
            'next_action_zh':'作者在页面上逐 Layout 决定通过／舍弃／返修（全部通过时必须填模板名）；'
                             '没有插件时 wake 落在日志里，人回对话说一声「已完成」。'}

def template_select(root, port=0, surface_only=False):
    """版式选择面：从 layout_catalog 里勾选要收进模板的家族。"""
    run(SCRIPTS/'generate_template_select_html.py', root)
    face=review_surface.describe('select')
    if surface_only:
        surface=review_surface.write_surface(root,'select')
        review_surface.validate_surface(root,'select')
        return {'status':'surface_ready','face':'select','surface':str(surface.resolve()),
                'entry':str((root/face['entry']).resolve()),
                'feedback_path':str(review_surface.feedback_path(root,'select').resolve()),
                'host_started':False,
                'next_action_zh':'把 surface 的绝对路径交给宿主的 review_open 工具（有插件时）；'
                                 '没有那个工具就重跑 template-select（不带 --surface-only）起本地宿主。'}
    info=review_surface.open_review(root,port=port,name='select')
    return {'status':'awaiting_user','face':'select','url':info['url'],'pid':info['pid'],
            'started':info['started'],'reused':info['reused'],'opened':info.get('opened',False),
            'surface':info['surface'],'entry':info['entry'],'feedback_path':info['feedback_path'],
            'wake_log':info['wake_log'],'host_state':str(review_surface.host_state_path(root,'select')),
            'next_action_zh':'作者勾选要收进模板的家族并提交；模型读 layout_selection.json，'
                             '再跑 apply_layout_selection.py 收窄 layouts.json。'}

def review_open(root, port=0, surface_only=False):
    """页面审阅：生成审阅页与 surface，然后交给公共件的宿主（有插件时是 DSH 侧栏）。"""
    make_review(root)
    if surface_only:
        surface=review_surface.write_surface(root)
        review_surface.validate_surface(root)
        return {'status':'surface_ready','surface':str(surface.resolve()),
                'entry':str((root/review_surface.PAGE_REL).resolve()),
                'feedback_path':str((root/review_surface.FEEDBACK_REL).resolve()),
                'host_started':False,
                'next_action_zh':'把 surface 的绝对路径交给宿主的 review_open 工具（有插件时）；'
                                 '没有那个工具就重跑 review（不带 --surface-only）起本地宿主。'}
    info=review_surface.open_review(root,port=port)
    return {'url':info['url'],'status':'awaiting_user','pid':info['pid'],'started':info['started'],
            'reused':info['reused'],'surface':info['surface'],'feedback_path':info['feedback_path'],
            'wake_log':info['wake_log'],'entry':str(root/review_surface.PAGE_REL),
            'host_state':str(review_surface.HOST_STATE_REL),
            'next_action_zh':'作者在页面上逐页审：每页提交只重出那一页；没有插件时 wake 落在日志里，'
                             '人回对话说一声「已完成」。'}

@contextmanager
def export_lock(directory):
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/'.export.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(lock,fcntl.LOCK_UN)


def _copy_atomic_alias(source_path, dest_path, suffix):
    fd, temporary = tempfile.mkstemp(prefix='.final_deck-', suffix=suffix, dir=dest_path.parent)
    os.close(fd)
    try:
        shutil.copyfile(source_path, temporary)
        os.replace(temporary, dest_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def latest_export(root, record):
    # The alias is convenient, not export evidence. Serialize alias and pointer updates.
    with export_lock(root / PROJECT):
        if record.get('output_path') and Path(record['output_path']).is_file():
            _copy_atomic_alias(record['output_path'], root / 'final_deck.pptx', '.pptx')
        if record.get('pdf_output_path') and Path(record['pdf_output_path']).is_file():
            _copy_atomic_alias(record['pdf_output_path'], root / 'final_deck.pdf', '.pdf')
        write(root / PROJECT / 'export.json', record)


PDF_PLAYWRIGHT_SNIPPET = r'''
from pathlib import Path
from playwright.sync_api import sync_playwright
import sys

html_path = Path(sys.argv[1])
pdf_path = Path(sys.argv[2])

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto(html_path.resolve().as_uri(), wait_until="load")
    page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
    page.wait_for_timeout(150)
    page.pdf(
        path=str(pdf_path),
        print_background=True,
        prefer_css_page_size=True,
        margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
    )
    browser.close()
'''

def _inline_svg_for_pdf(svg_path, idx, width, height, root_dir=None):
    raw_svg = svg_path.read_text(encoding='utf-8-sig')
    return inline_svg_document(
        raw_svg,
        svg_path,
        root_dir or svg_path.parents[1],
        id_prefix=f'pdfsvg_{idx}_',
        image_mode='file_uri',
        fallback_size=(width, height),
        set_review_attrs=False,
        set_explicit_size=True,
    )


def build_pdf_html(frozen):
    frame = frame_from_manifest({'canvas': frozen.get('canvas')})
    w, h = frame.width, frame.height
    frozen_pages = {p['page_key']: p for p in frozen['pages']}
    sections = []
    for idx, key in enumerate(frozen['order'], 1):
        svg_path = Path(frozen['root']) / frozen_pages[key]['svg']
        inline_svg = _inline_svg_for_pdf(svg_path, idx, w, h, root_dir=frozen['root'])
        sections.append(f'<section class="slide">{inline_svg}</section>')
    return (
        '<!doctype html><html><head><meta charset="utf-8"><style>'
        f'@page {{ size: {w}px {h}px; margin: 0; }}'
        '* { box-sizing: border-box; }'
        'html, body { margin: 0; padding: 0; background: transparent; }'
        f'.slide {{ width: {w}px; height: {h}px; margin: 0; padding: 0; overflow: hidden; '
        'break-after: page; page-break-after: always; }'
        '.slide:last-child { break-after: auto; page-break-after: auto; }'
        f'.slide svg {{ display: block; width: {w}px; height: {h}px; }}'
        '</style></head><body>' + ''.join(sections) + '</body></html>'
    )


def _export_pdf_file(frozen, draft_pdf, expected_pages):
    html = build_pdf_html(frozen)
    with tempfile.TemporaryDirectory(prefix='ppt-pdf-') as tmpdir:
        html_path = Path(tmpdir) / 'deck.html'
        html_path.write_text(html, encoding='utf-8')
        run('-c', PDF_PLAYWRIGHT_SNIPPET, html_path, draft_pdf)
    if not draft_pdf.is_file() or draft_pdf.read_bytes()[:5] != b'%PDF-':
        raise ValueError('Chromium PDF export did not produce a valid PDF file')
    try:
        import fitz
    except ImportError:
        fitz = None
    if fitz is not None:
        with fitz.open(draft_pdf) as doc:
            if doc.page_count != expected_pages:
                raise ValueError('PDF export page count differs')


def _validate_existing_export(job, rec, frozen):
    pptx_target = job / 'final_deck.pptx'
    pdf_target = job / 'final_deck.pdf'
    if rec.get('snapshot_sha256') != sha(frozen['path']):
        raise ValueError('Recorded export is damaged; preserve it and export a new snapshot')
    has_pptx = bool(rec.get('output_path') or rec.get('pptx_sha256'))
    has_pdf = bool(rec.get('pdf_output_path') or rec.get('pdf_sha256'))
    if not has_pptx and not has_pdf:
        raise ValueError('Recorded export is damaged; preserve it and export a new snapshot')
    if has_pptx:
        if not pptx_target.is_file() or rec.get('pptx_sha256') != sha(pptx_target):
            raise ValueError('Recorded export is damaged; preserve it and export a new snapshot')
        for filename, hash_key in (('speaker_notes.json', 'notes_sha256'),
                                   ('conversion.json', 'conversion_report_sha256')):
            artifact = job / filename
            if not artifact.is_file() or rec.get(hash_key) != sha(artifact):
                raise ValueError('Recorded export is damaged; preserve it and export a new snapshot')
    if has_pdf:
        if not pdf_target.is_file() or rec.get('pdf_sha256') != sha(pdf_target):
            raise ValueError('Recorded export is damaged; preserve it and export a new snapshot')
    return has_pptx, has_pdf


def export(root, snapshot_path=None, fmt='pptx'):
    if fmt not in ('pptx', 'pdf', 'both'):
        raise ValueError(f'Unsupported export format: {fmt}')
    root = Path(root).resolve()
    if snapshot_path is not None:
        frozen = load_snapshot(root, snapshot_path)
    else:
        sync(root)
        frozen = snapshot(root, purpose='slides')
    v = {p['page_key']: p['revision'] for p in frozen['pages']}
    problems = layout_check(root, frozen['order'], export_snapshot=frozen)
    if problems:
        raise ValueError('检查画面在导出时拦下了这些页面，先修再导出：' + json.dumps(problems, ensure_ascii=False))
    want_pptx = fmt in ('pptx', 'both')
    want_pdf = fmt in ('pdf', 'both')
    job = root / OUTPUT / frozen['snapshot_id']
    with export_lock(job):
        record_path = job / 'export.json'
        pptx_target = job / 'final_deck.pptx'
        pdf_target = job / 'final_deck.pdf'
        rec = read(record_path, {})
        has_pptx = has_pdf = False
        if rec:
            has_pptx, has_pdf = _validate_existing_export(job, rec, frozen)
        need_pptx = want_pptx and not has_pptx
        need_pdf = want_pdf and not has_pdf
        if rec and not need_pptx and not need_pdf:
            latest_export(root, rec)
            return rec

        frozen_pages = {p['page_key']: p for p in frozen['pages']}
        if not rec:
            rec = {
                'snapshot_id': frozen['snapshot_id'],
                'snapshot_path': frozen['path'],
                'snapshot_sha256': sha(frozen['path']),
                'versions': v,
                'order': frozen['order'],
                'route': 'slides',
                'page_count': len(v),
                'template_verification': 'intrinsic_svg_only',
            }

        if need_pptx:
            notes_path = job / 'speaker_notes.json'
            report_path = job / 'conversion.json'
            notes = {p['page_key'] + '.svg': p.get('notes', '') for p in frozen['pages']}
            write(notes_path, notes)
            draft = job / '.final_deck.pptx'
            run(SCRIPTS / 'native_svg_to_ppt.py',
                *[Path(frozen['root']) / frozen_pages[k]['svg'] for k in frozen['order']],
                '-o', draft, '--auto-size', '--match-aspect', '--strict-missing-images',
                '--notes', notes_path, '--report', report_path)
            from pptx import Presentation
            prs = Presentation(draft)
            if len(prs.slides) != len(v):
                raise ValueError('Export page count differs')
            os.replace(draft, pptx_target)
            rec.update({
                'output_path': str(pptx_target),
                'pptx_sha256': sha(pptx_target),
                'notes_path': str(notes_path),
                'notes_sha256': sha(notes_path),
                'conversion_report': str(report_path),
                'conversion_report_sha256': sha(report_path),
                'converter': 'native_svg_to_ppt.py:sha256:' + sha(SCRIPTS / 'native_svg_to_ppt.py'),
            })
            has_pptx = True

        if need_pdf:
            draft_pdf = job / '.final_deck.pdf'
            _export_pdf_file(frozen, draft_pdf, len(v))
            os.replace(draft_pdf, pdf_target)
            rec.update({
                'pdf_output_path': str(pdf_target),
                'pdf_sha256': sha(pdf_target),
                'pdf_renderer': 'playwright_chromium',
            })
            has_pdf = True

        rec['format'] = 'both' if (has_pptx and has_pdf) else ('pdf' if has_pdf else 'pptx')
        write(record_path, rec)
        latest_export(root, rec)
        event(root, 'export', **rec)
        return rec


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('project_dir');sub=p.add_subparsers(dest='command',required=True)
    c=sub.add_parser('check',help='Check selected pages or all pages; keys are space-separated')
    c.add_argument('--pages',nargs='+',help='Example: --pages p24 p29 p32 (no commas)')
    c.add_argument('--summary',action='store_true',help='Compact JSON: result, cache, issue codes, copy status, token and PNG')
    c=sub.add_parser('review')
    c.add_argument('--surface-only','--no-host',dest='surface_only',action='store_true',
                   help='只生成页面、写 surface、校验 surface 并报出它的绝对路径；不起宿主、不开浏览器'
                        '（宿主有 review_open 工具时用这条；没有就用不带开关的那条）')
    ex=sub.add_parser('export')
    ex.add_argument('--snapshot',help='Use this exact verified workbench snapshot.json; invalid input never falls back to current pages')
    ex.add_argument('--format',choices=['pptx','pdf','both'],default='pptx',help='Output format: pptx (default), pdf (Chromium vector print), or both')
    t=sub.add_parser('template-review');t.add_argument('--port',type=int,default=0)
    t.add_argument('--surface-only','--no-host',action='store_true',dest='surface_only')
    ts=sub.add_parser('template-select');ts.add_argument('--port',type=int,default=0)
    ts.add_argument('--surface-only','--no-host',action='store_true',dest='surface_only')
    a=p.parse_args();root=Path(a.project_dir).expanduser().resolve()
    try:
        if a.command=='check':
            result=check(root,a.pages)
            if a.summary:result=check_summary(result)
        elif a.command=='review':result=review_open(root,surface_only=a.surface_only)
        elif a.command=='export':result=export(root,snapshot_path=a.snapshot,fmt=a.format)
        elif a.command=='template-review':result=template_review(root,port=a.port,surface_only=a.surface_only)
        elif a.command=='template-select':result=template_select(root,port=a.port,surface_only=a.surface_only)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if a.command=='check' and any(x.get('validation_status',x['status']) in {'blocked','fix'} for x in result['pages']):raise SystemExit(1)
    except (ValueError,OSError,ET.ParseError) as e:print(json.dumps({'error':str(e)},ensure_ascii=False));raise SystemExit(1)
if __name__=='__main__':main()
