#!/usr/bin/env python3
"""Validate a character config against schema/character.schema.json (stdlib only, no jsonschema needed).

  python3 config_check.py characters/<name>/character.json

Implements the JSON Schema subset the schema uses ($ref, type, enum, pattern, min/max, items,
properties, patternProperties, additionalProperties, required, propertyNames, uniqueItems, if/then/else) and adds
pipeline checks a schema can't express (files exist, keys needed by the stages that will run).
Every message is Korean + English so a non-programmer can fix the file.
"""
import difflib, json, os, re, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SCHEMA_PATH = os.path.join(ROOT, 'schema', 'character.schema.json')
TYPE_KO = {'object': '객체 {…}', 'array': '목록 […]', 'string': '문자열 "…"', 'number': '숫자',
           'integer': '정수', 'boolean': 'true/false'}


# What each garments/<type>.py builds (tests/test_config.py keeps this in sync with the make_obj calls) and the
# palette defaults from garments/__init__.py. Merged trims (GoldTrim, Trim_*) depend on several garments: not checked.
GARMENT_OBJECTS = {
    'open_coat': ['Coat', 'CoatButton'], 'bell_sleeves': ['Sleeve.L', 'Sleeve.R', 'CuffGems'], 'hood_down': ['Hood'],
    'stand_collar': ['StandCollar', 'CollarTrim', 'CollarButton'],
    'brooch_bolo': ['BroochFrame', 'BroochGem', 'BroochShine', 'BoloCords'], 'belt_chain': ['Belt', 'Buckle', 'Chain'],
    'cape': ['Cape'], 'long_skirt_overlay': ['Skirt'], 'ribbon_tie': ['RibbonTie'], 'thigh_highs': ['ThighHighs'],
}
ALL_GARMENT_OBJECTS = {o for objs in GARMENT_OBJECTS.values() for o in objs}
DEFAULT_OUTFIT = ['open_coat', 'bell_sleeves', 'hood_down', 'stand_collar', 'brooch_bolo', 'belt_chain']
PALETTE = ['coat', 'lining', 'lining_dark', 'trim', 'gem', 'black']


class ConfigError(Exception):
    """Raised with a ready-to-print, bilingual list of problems."""


def _type_ok(v, t):
    if t == 'object':
        return isinstance(v, dict)
    if t == 'array':
        return isinstance(v, list)
    if t == 'string':
        return isinstance(v, str)
    if t == 'boolean':
        return isinstance(v, bool)
    if t == 'integer':
        return isinstance(v, int) and not isinstance(v, bool)
    if t == 'number':
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return True


def _jtype(v):
    for t in ('boolean', 'integer', 'number', 'string', 'array', 'object'):
        if _type_ok(v, t):
            return t
    return 'null' if v is None else type(v).__name__


def _fmt_path(path):
    out = ''
    for p in path:
        out += f'[{p}]' if isinstance(p, int) else (f'.{p}' if out else str(p))
    return out or '(파일 전체 / whole file)'


def _suggest(word, choices):
    m = difflib.get_close_matches(str(word), [str(c) for c in choices], n=3, cutoff=0.6)
    return f" — 혹시 / did you mean: {', '.join(m)}?" if m else ''


class _Validator:
    def __init__(self, schema):
        self.root = schema
        self.errors = []

    def err(self, path, ko, en):
        self.errors.append(f'{_fmt_path(path)}: {ko} / {en}')

    def resolve(self, s):
        while '$ref' in s:
            ref = s['$ref']
            if not ref.startswith('#/'):
                raise ValueError(f'unsupported $ref {ref}')
            tgt = self.root
            for part in ref[2:].split('/'):
                tgt = tgt[part]
            s = {**tgt, **{k: v for k, v in s.items() if k != '$ref'}}
        return s

    def sub(self, v, s, path):
        """Errors v would get against s, without recording them."""
        saved, self.errors = self.errors, []
        try:
            self.check(v, s, path)
            return self.errors
        finally:
            self.errors = saved

    def check(self, v, s, path):
        s = self.resolve(s)
        t = s.get('type')
        if t and not _type_ok(v, t):
            if 'x-error-ko' in s:
                self.err(path, f"{s['x-error-ko']} ('{v}')", f"{s['x-error-en']} (got {json.dumps(v, ensure_ascii=False)[:60]})")
            else:
                self.err(path, f'{TYPE_KO.get(t, t)} 이어야 하는데 {TYPE_KO.get(_jtype(v), _jtype(v))} 입니다',
                         f'expected {t}, got {_jtype(v)} ({json.dumps(v, ensure_ascii=False)[:60]})')
            return
        if 'anyOf' in s:
            tries = [self.sub(v, b, path) for b in s['anyOf']]
            if all(tries):
                if 'x-error-ko' in s:
                    enums = [x for b in s['anyOf'] for x in self.resolve(b).get('enum', [])]
                    self.err(path, f"{s['x-error-ko']} ({json.dumps(v, ensure_ascii=False)[:60]})",
                             f"{s['x-error-en']} (got {json.dumps(v, ensure_ascii=False)[:60]}){_suggest(v, enums) if enums else ''}")
                else:
                    self.errors += min(tries, key=len)
                return
        for b in s.get('allOf', []):
            self.check(v, b, path)
        if 'if' in s:
            branch = 'else' if self.sub(v, s['if'], path) else 'then'
            if branch in s:
                self.check(v, s[branch], path)
        if 'const' in s and v != s['const']:
            self.err(path, f"{json.dumps(s['const'], ensure_ascii=False)} 이어야 합니다", f"must be {json.dumps(s['const'])}")
        if 'enum' in s and v not in s['enum']:
            choices = s['enum']
            listing = ', '.join(map(str, choices)) if len(choices) <= 12 else f'정해진 {len(choices)}개 이름 중 하나'
            self.err(path, f"'{v}' 은(는) 허용되지 않는 값입니다 (가능: {listing})",
                     f"'{v}' is not allowed{_suggest(v, choices)}")
        if isinstance(v, str):
            if len(v) < s.get('minLength', 0):
                self.err(path, '비어 있으면 안 됩니다', 'must not be empty')
            if 'pattern' in s and not re.search(s['pattern'], v):
                self.err(path, f"{s.get('x-error-ko', '형식이 맞지 않습니다')} ('{v}')",
                         f"{s.get('x-error-en', 'does not match ' + s['pattern'])} (got '{v}')")
            if s.get('format') == 'regex':
                try:
                    re.compile(v)
                except re.error as e:
                    self.err(path, f"정규식(regex) 오류: {e} ('{v}')", f"invalid regular expression: {e} (got '{v}')")
        if _type_ok(v, 'number'):
            if 'exclusiveMinimum' in s and v <= s['exclusiveMinimum']:
                self.err(path, f"{s['exclusiveMinimum']} 보다 커야 합니다 (현재 {v})", f"must be > {s['exclusiveMinimum']} (got {v})")
            if 'minimum' in s and v < s['minimum']:
                self.err(path, f"{s['minimum']} 이상이어야 합니다 (현재 {v})", f"must be >= {s['minimum']} (got {v})")
            if 'maximum' in s and v > s['maximum']:
                self.err(path, f"{s['maximum']} 이하여야 합니다 (현재 {v})", f"must be <= {s['maximum']} (got {v})")
        if isinstance(v, list):
            n = len(v)
            lo, hi = s.get('minItems'), s.get('maxItems')
            if lo is not None and hi is not None and lo == hi and n != lo:
                self.err(path, f'정확히 {lo}개 항목이 필요합니다 (현재 {n}개)', f'needs exactly {lo} items (got {n})')
            else:
                if lo is not None and n < lo:
                    self.err(path, f'최소 {lo}개 항목이 필요합니다 (현재 {n}개)', f'needs at least {lo} items (got {n})')
                if hi is not None and n > hi:
                    self.err(path, f'최대 {hi}개까지 가능합니다 (현재 {n}개)', f'allows at most {hi} items (got {n})')
            if s.get('uniqueItems'):
                seen = set()
                for x in v:
                    k = json.dumps(x, sort_keys=True)
                    if k in seen:
                        self.err(path, f'중복된 항목: {x}', f'duplicate item: {x}')
                    seen.add(k)
            pre = s.get('prefixItems', [])
            for i, x in enumerate(v):
                if i < len(pre):
                    self.check(x, pre[i], path + [i])
                elif 'items' in s:
                    self.check(x, s['items'], path + [i])
        if isinstance(v, dict):
            for k in s.get('required', []):
                if k not in v:
                    self.err(path, f"필수 키 '{k}' 가 없습니다", f"required key '{k}' is missing")
            if len(v) < s.get('minProperties', 0):
                self.err(path, f"최소 {s['minProperties']}개 항목이 필요합니다", f"needs at least {s['minProperties']} entries")
            props = s.get('properties', {})
            pats = s.get('patternProperties', {})
            for k, x in v.items():
                if 'propertyNames' in s:
                    before = len(self.errors)
                    self.check(k, s['propertyNames'], path + [k])
                    if len(self.errors) > before:
                        continue
                if k in props:
                    self.check(x, props[k], path + [k])
                    continue
                hit = [ps for p, ps in pats.items() if re.search(p, k)]
                for ps in hit:
                    self.check(x, ps, path + [k])
                if hit:
                    continue
                ap = s.get('additionalProperties', True)
                if ap is False:
                    allowed = list(props)
                    self.err(path + [k], f"알 수 없는 키입니다 (오타? 가능한 키: {', '.join(allowed)})",
                             f"unknown key{_suggest(k, allowed) or ' (allowed: ' + ', '.join(allowed) + ')'}")
                elif isinstance(ap, dict):
                    self.check(x, ap, path + [k])


def load_schema():
    with open(SCHEMA_PATH, encoding='utf-8') as f:
        return json.load(f)


def schema_errors(cfg, schema=None):
    v = _Validator(schema or load_schema())
    v.check(cfg, v.root, [])
    return v.errors


def _no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ConfigError(f"같은 키 '{k}' 가 두 번 있습니다 (하나를 지우세요) / duplicate key '{k}' (delete one)")
        d[k] = v
    return d


def load_config(path):
    """Parse JSON with friendly errors (syntax, duplicate keys)."""
    if not os.path.exists(path):
        raise ConfigError(f'설정 파일이 없습니다 / config file not found: {path}')
    try:
        with open(path, encoding='utf-8-sig') as f:
            return json.load(f, object_pairs_hook=_no_dupes)
    except json.JSONDecodeError as e:
        raise ConfigError(
            f'JSON 문법 오류 {e.lineno}번째 줄 {e.colno}번째 글자 / JSON syntax error at line {e.lineno}, column {e.colno}: {e.msg}\n'
            '  흔한 원인 / common causes: 마지막 항목 뒤 쉼표(,) / trailing comma, 따옴표 누락 / missing quotes, '
            '// 주석 (JSON은 주석 불가, "_메모" 키를 쓰세요) / comments are not allowed, use a "_note" key') from None
    except UnicodeDecodeError:
        raise ConfigError('파일을 UTF-8로 저장해 주세요 / save the file as UTF-8') from None


def pipeline_errors(cfg, stages, root=ROOT):
    """Checks that depend on the filesystem and on which stages will run."""
    errs = []
    for key, what_ko in (('base', '베이스 모델'), ('reference', '참고 그림')):
        p = cfg.get(key)
        if isinstance(p, str) and not os.path.exists(os.path.join(root, p)):
            errs.append(f"{key}: {what_ko} 파일이 없습니다 '{p}' (저장소 폴더 기준 경로) / file not found '{p}' (path is relative to the repo root)")
    if 'ai' in stages and 'ai' not in cfg:
        errs.append("ai: ai 단계를 실행하려면 'ai' 설정이 필요합니다 (ai 없이 하려면 --only 로 단계를 고르세요) / "
                    "the ai stage needs an 'ai' section (or leave it out with --only)")
    if 'bake' in stages and 'project' not in cfg:
        errs.append("project: bake 단계를 실행하려면 'project' 목록이 필요합니다 / the bake stage needs a 'project' list")
    outfit = cfg.get('outfit') if isinstance(cfg.get('outfit'), dict) else {}
    specs = outfit.get('garments') or [{'type': t} for t in DEFAULT_OUTFIT]
    specs = [g for g in specs if isinstance(g, dict) and g.get('type') in GARMENT_OBJECTS]
    built = {o for g in specs for o in GARMENT_OBJECTS[g['type']]} | {'Body', 'Face', 'Hair001'}
    for i, name in enumerate(cfg.get('project') or []):
        if isinstance(name, str) and name in ALL_GARMENT_OBJECTS and name not in built:
            maker = next(t for t, objs in GARMENT_OBJECTS.items() if name in objs)
            errs.append(f"project[{i}]: '{name}' 은(는) outfit.garments 에 '{maker}' 가 없어서 만들어지지 않습니다 / "
                        f"'{name}' is only built by the '{maker}' garment, which is not in outfit.garments")
    palette = set(PALETTE) | set(outfit.get('colors') or {})
    for i, g in enumerate(specs):
        cols = (g.get('params') or {}).get('colors') or {}
        for role, val in (cols.items() if isinstance(cols, dict) else []):
            if isinstance(val, str) and val not in palette:
                errs.append(f"outfit.garments[{i}].params.colors.{role}: '{val}' 은(는) outfit.colors 에 없는 색 이름입니다 / "
                            f"'{val}' is not a colour name in outfit.colors{_suggest(val, sorted(palette))}")
    return errs


def validate_file(path, stages=None, root=ROOT):
    """Load + validate; returns the config dict or raises ConfigError with every problem listed."""
    cfg = load_config(path)
    errs = schema_errors(cfg)
    if isinstance(cfg, dict):
        errs += pipeline_errors(cfg, stages or [], root)
    if errs:
        raise ConfigError(f'설정 파일에 문제가 {len(errs)}개 있습니다 / {len(errs)} problem(s) in {path}:\n'
                          + '\n'.join('  - ' + e for e in errs)
                          + '\n  필드 설명 / field guide: characters/_template/README.ko.md')
    return cfg


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        validate_file(sys.argv[1], ['toon', 'style', 'build', 'polish', 'views', 'ai', 'bake', 'parts', 'pose', 'export'])
    except ConfigError as e:
        sys.exit(str(e))
    print(f'OK: {sys.argv[1]} 설정이 올바릅니다 / config is valid')
