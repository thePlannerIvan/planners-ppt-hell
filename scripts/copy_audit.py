"""Bidirectional advisory SVG text comparison against confirmed page_content, never a fact audit."""
import hashlib
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

_STRUCTURAL_RE = re.compile(r'(?:\d{1,2}[.)、]?|[•·●○▪■□→←↑↓↔—–─|/]+)')
_LIST_PREFIX_RE = re.compile(r'^\s*(?:>\s*|[-*+•·●○▪■□]\s+|\d+[.)、]\s+)')
_MD_RULE_RE = re.compile(r'^[\s|:\-*_=─—]+$')
_CLAUSE_SPLIT_RE = re.compile(r'[。！？；|]+|(?<!\d)[.!?](?!\d)')


def normalized(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value or ''))


def manuscript_text(value):
    value = re.sub(r'!\[[^\]]*\]\([^\n]*?\)', '', str(value or ''))
    value = re.sub(r'\[([^\]]+)\]\([^\n]*?\)', r'\1', value)
    value = re.sub(r'(?m)^\s{0,3}#{1,6}\s+', '', value)
    value = re.sub(r'(\*\*|__)(.+?)\1', r'\2', value)
    value = re.sub(r'(?<!\w)([*_])(.+?)\1(?!\w)', r'\2', value)
    return value.replace('`', '')


def baseline_clauses(title, content):
    """Extract meaningful normalized-comparable clauses from confirmed title and content."""
    clauses = []
    seen = set()
    for source_name, raw in (('title', title), ('content', content)):
        plain = manuscript_text(raw)
        for raw_line in plain.splitlines():
            line = _LIST_PREFIX_RE.sub('', raw_line).strip()
            if not line or _MD_RULE_RE.fullmatch(line):
                continue
            for part in _CLAUSE_SPLIT_RE.split(line):
                clause = part.strip()
                norm = normalized(clause)
                if len(norm) < 2 or _STRUCTURAL_RE.fullmatch(norm) or re.fullmatch(r'[\W_]+', norm):
                    continue
                if norm in seen:
                    continue
                seen.add(norm)
                clauses.append((source_name, clause, norm))
    return clauses


def audit_copy(root, document, page, svg_path):
    baseline = Path(root) / '_internal/01_content/page_content.json'
    result = {'status': 'unchecked', 'baseline': str(baseline), 'page_key': page['page_key'],
              'issues': [], 'suspect_text': [], 'missing_text': [], 'structural_text': [],
              'scope': 'Bidirectional SVG text vs confirmed page copy (additions and omissions); excludes raster text and factual accuracy'}
    if page.get('copy_confirmed') is not True:
        result['reason'] = 'Current page title/content are not marked copy_confirmed.'
        return result
    manifest_path = Path(root) / '_internal/00_project/page_manifest.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    upstream = manifest.get('upstream') if isinstance(manifest.get('upstream'), dict) else {}
    source_path = upstream.get('source_path') or document.get('source_path')
    expected = upstream.get('source_sha256') or document.get('source_sha256')
    if source_path and expected:
        source = Path(source_path)
        if not source.is_absolute():
            source = Path(root) / source
        try:
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError('Source changed; refresh confirmed page content before comparing.')
        except (OSError, ValueError) as exc:
            result['reason'] = str(exc)
            return result
        result['source'] = str(source)
    fields = [page.get('title', ''), page.get('content', '')]
    allowed = normalized('\n'.join(manuscript_text(x) for x in fields))
    result['baseline_sha256'] = hashlib.sha256(allowed.encode()).hexdigest()
    tree = ET.parse(svg_path).getroot()
    runs = []
    def visit(node, hidden=False):
        tag = node.tag.split('}')[-1]
        hidden = hidden or tag in {'defs', 'clipPath', 'mask', 'pattern', 'symbol', 'metadata', 'title', 'desc'}
        hidden = hidden or node.get('display') == 'none' or bool(re.search(r'display\s*:\s*none', node.get('style', '')))
        if tag == 'text' and not hidden:
            text = ''.join(node.itertext())
            value = normalized(text)
            if value:
                runs.append((node.get('data-workbench-id') or node.get('id'), text, value))
            return
        for child in node:
            visit(child, hidden)
    visit(tree)
    for identity, text, value in runs:
        entry = {'element_id': identity, 'text': text}
        if _STRUCTURAL_RE.fullmatch(value):
            result['structural_text'].append(entry)
        elif value not in allowed:
            result['suspect_text'].append(entry)
    svg_concat = ''.join(value for _, _, value in runs)
    for source_name, clause, norm in baseline_clauses(page.get('title', ''), page.get('content', '')):
        if norm not in svg_concat:
            result['missing_text'].append({'source': source_name, 'text': clause})
    issues = []
    if result['suspect_text']:
        issues.append({'code': 'COPY_NOT_IN_BASELINE', 'message': 'SVG contains text not found in the confirmed page copy; review additions or authorized revisions.'})
    if result['missing_text']:
        issues.append({'code': 'COPY_MISSING_FROM_SVG', 'message': 'Confirmed page title/content contains segments missing or truncated in SVG text; review omissions.'})
    result['issues'] = issues
    result['status'] = 'warning' if issues else 'matched'
    return result
