"""Unified single-file review HTML assembler and source fingerprint helper."""
import base64
import json
import re
from pathlib import Path

from project_state import sha
from review_surface import resolve_module

ASSETS_DIR = Path(__file__).resolve().parents[2] / 'assets' / 'review'
SHELL_PATH = ASSETS_DIR / 'shell.html'
UI_BASE_CSS_PATH = ASSETS_DIR / 'ui-base.css'
WORKBENCH_CSS_PATH = ASSETS_DIR / 'workbench.css'
LOGICS_MARK_PATH = ASSETS_DIR / 'logics-mark.svg'
ICONS_JS_PATH = ASSETS_DIR / 'icons.js'

ROUTE_SCRIPTS = {
    'slides': (
        'icons.js',
        'js/core/transport.js',
        'js/core/rail.js',
        'js/core/stage-viewer.js',
        'js/core/annotations.js',
        'js/slides/state-store.js',
        'js/slides/selection-edit.js',
        'js/slides/find-replace.js',
        'js/slides/galleries.js',
        'js/slides/controller.js',
    ),
    'template': (
        'icons.js',
        'js/core/transport.js',
        'js/core/rail.js',
        'js/core/stage-viewer.js',
        'js/core/annotations.js',
        'js/template/review-controller.js',
    ),
    'template-select': (
        'icons.js',
        'js/core/transport.js',
        'js/template/select-controller.js',
    ),
}


def shell_template_path():
    """Return the shared HTML shell path."""
    return SHELL_PATH


def _dsh_tokens_path():
    return resolve_module('planners-review-core') / 'assets' / 'dsh-tokens.css'


def all_participating_files():
    """Return all deterministic source files that participate in workbench HTML assembly."""
    script_files = sorted(ASSETS_DIR.glob('js/**/*.js'))
    files = [
        Path(__file__).resolve(),
        SHELL_PATH,
        UI_BASE_CSS_PATH,
        WORKBENCH_CSS_PATH,
        LOGICS_MARK_PATH,
        ICONS_JS_PATH,
        *script_files,
        _dsh_tokens_path(),
    ]
    return [path for path in files if path.is_file()]


def builder_fingerprint():
    """Compute combined hash across all participating CSS, JS, HTML shell, tokens, and builder."""
    return ':'.join(sha(path) for path in all_participating_files())


_PLACEHOLDER_RE = re.compile(
    r'__(?:DSH_TOKENS|UI_BASE_CSS|WORKBENCH_CSS|DATA|SCRIPTS)__'
)
_CLOSING_SCRIPT_RE = re.compile(r'</script', re.IGNORECASE)


def _safe_inline_script(source):
    return _CLOSING_SCRIPT_RE.sub(r'<\\/script', source)


def _ui_base_css():
    base_css = UI_BASE_CSS_PATH.read_text(encoding='utf-8')
    logo_svg = LOGICS_MARK_PATH.read_text(encoding='utf-8')
    encoded = base64.b64encode(logo_svg.encode('utf-8')).decode('ascii')
    return base_css + '\n:root {--review-brand-image:url("data:image/svg+xml;base64,' + encoded + '");}'


def build_review_html(route, data, template_path=None):
    """Assemble a self-contained single-file review HTML page for the requested route."""
    if route not in ROUTE_SCRIPTS:
        raise ValueError(f'Unknown review route: {route!r}')
    tpl_file = Path(template_path) if template_path else SHELL_PATH
    if not tpl_file.is_file():
        tpl_file = SHELL_PATH
    template = tpl_file.read_text(encoding='utf-8')
    tokens = _dsh_tokens_path().read_text(encoding='utf-8')
    ui_css = _ui_base_css()
    workbench_css = WORKBENCH_CSS_PATH.read_text(encoding='utf-8')
    scripts = '\n'.join(
        _safe_inline_script((ASSETS_DIR / rel).read_text(encoding='utf-8'))
        for rel in ROUTE_SCRIPTS[route]
    )
    payload = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')
    replacements = {
        '__DSH_TOKENS__': tokens,
        '__UI_BASE_CSS__': ui_css,
        '__WORKBENCH_CSS__': workbench_css,
        '__DATA__': payload,
        '__SCRIPTS__': scripts,
    }
    return _PLACEHOLDER_RE.sub(lambda match: replacements[match.group(0)], template)
