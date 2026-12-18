"""
Node · TypeScript 팩 검사 — check_code.py 가 불러 쓴다.

  check(ctx)       추가된 줄에서 규칙 위반 찾기          logging · sensitive-log
  lint(ctx, paths) 바뀐 JS · TS 파일에 prettier --check · eslint · tsc --noEmit (설정 · 도구가 있을 때만 — node_modules/.bin)
  post_edit_match  Claude 편집 직후 훅이 검사할 파일인지
  command_vars     harness 명령의 {npx} · {test} · {pm} 값 (lock 파일 · package.json 의 테스트 도구로 정한다)
  init_config      harness init 이 새 config.json 에 넣을 값 (있는 src/ · test/ · tests/ 폴더)

  TDD Guard 연결 (scripts/tdd.py): is_test · has_tests · test_for · import_keys · prepare · run_tests (vitest · jest · node:test)

설정 (config.json "node", 모두 선택)
  console    "deny"(기본) · "allow" — console.log · debug · info · trace · dir · table 검사 (warn · error 는 항상 허용)
  typecheck  true(기본) · false — lint 때 tsc --noEmit
  test_runner "vitest" · "jest" · "node" — package.json 으로 추정한 값을 덮어쓴다

ctx: added {경로: [(줄번호, 내용)]} · new {새 파일} · root · cfg · report(rule, path, line, message, doc) · is_comment(text)
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RULE = ".harness/core/packs/node/rules/typescript.md"
TESTING_RULE = ".harness/core/packs/node/rules/testing.md"

CODE_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
TS_EXT = (".ts", ".tsx", ".mts", ".cts")
GENERATED = re.compile(r"(\.d\.[cm]?ts$|\.generated\.[cm]?[jt]sx?$|(^|/)__generated__/|(^|/)(node_modules|dist|build|coverage|\.next)/)")
TEST_NAME_RE = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
TEST_MARK_RE = re.compile(r"(?<![\w.])(it|test|describe)(\.(only|skip|each|concurrent|todo)\b[^(\n]*)?\s*\(")

CONSOLE_RE = re.compile(r"(?<![\w.])console\.(log|debug|info|trace|dir|table)\s*\(")
LOG_CALL_RE = re.compile(r"(?<![\w.])(console|\w*[Ll]ogger|log)\.(log|debug|info|warn|error|trace|fatal)\s*\(")
INTERP_RE = re.compile(r"\$\{([^}]*)\}")
STRING_RE = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`")
SENSITIVE_RE = re.compile(r"(?i)(token|password|passwd|secret|authorization|cookie|credential|api_?key|private_?key|"
                          r"refresh|session_?id|\bheaders\b)")
# 상태만 남기는 표현 (있음/없음 · 길이 · 개수 · 가린 값)
MASKED_RE = re.compile(r"(?i:mask|redact|\.length\b|count|!!|Boolean\(|!= ?null|== ?null|!== ?undefined|=== ?undefined)|\bhas[A-Z_]"
                       # 인증 정보 자체가 아닌 것을 가리키는 이름 (예: tokensError · tokenType · cookieExpiresAt)
                       r"|[a-z](Error|Err|Type|Status|Exists?|Expir\w*|Count)\b")


# ── 경로 ──────────────────────────────────────────────────

def _is_code(path):
    return path.endswith(CODE_EXT) and not GENERATED.search(path)


def is_test(path):
    if not path.endswith(CODE_EXT):
        return False
    return bool(TEST_NAME_RE.search(path)) or "/__tests__/" in f"/{path}" or path.startswith(("test/", "tests/"))


def has_tests(text):
    """describe · it · test 가 없는 테스트 폴더 파일은 헬퍼(픽스처 · 가짜 구현) — 실행 결과가 없다."""
    return bool(TEST_MARK_RE.search(text))


def _is_source(ctx, path):
    if not _is_code(path) or is_test(path):
        return False
    dirs = tuple(ctx.cfg.get("source_dirs", []))
    return path.startswith(dirs) if dirs else True


def post_edit_match(path):
    return _is_code(path)


# ── 규칙 검사 ─────────────────────────────────────────────

def _sensitive_args(text, start):
    """로그 호출 뒤의 인자에서 인증 정보로 보이는 식 — 문자열 리터럴은 빼고, 템플릿 보간은 넣는다."""
    rest = text[start:]
    exprs = INTERP_RE.findall(rest)
    exprs += re.split(r"[,{}()]", STRING_RE.sub("", rest))
    return [e for e in exprs if SENSITIVE_RE.search(e) and not MASKED_RE.search(e)]


def check(ctx):
    node = ctx.cfg.get("node") or {}
    deny_console = node.get("console", "deny") != "allow"
    for path, lines in sorted(ctx.added.items()):
        if not _is_source(ctx, path):
            continue
        for no, text in lines:
            if ctx.is_comment(text):
                continue
            if deny_console and CONSOLE_RE.search(text):
                ctx.report("logging", path, no,
                           "console.log · debug · info 를 남기지 않는다 — 운영 로그는 프로젝트 로거 (또는 console.warn · error)", RULE)
            m = LOG_CALL_RE.search(text)
            if m and _sensitive_args(text, m.end()):
                ctx.report("sensitive-log", path, no,
                           "토큰 · 비밀번호 · 헤더 등 인증 정보를 로그에 넣지 않는다 (있음/없음 · 길이 같은 상태만)", RULE)


# ── 도구 · 명령 ───────────────────────────────────────────

def _package_json(root):
    try:
        return json.loads((Path(root) / "package.json").read_text())
    except (OSError, ValueError):
        return {}


def _deps(root):
    pkg = _package_json(root)
    return {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}


def package_manager(root):
    root = Path(root)
    for lock, pm in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lockb", "bun"), ("bun.lock", "bun")):
        if (root / lock).exists():
            return pm
    return "npm"


def test_runner(root, cfg=None):
    forced = ((cfg or {}).get("node") or {}).get("test_runner")
    if forced:
        return forced
    deps = _deps(root)
    if "vitest" in deps:
        return "vitest"
    if "jest" in deps:
        return "jest"
    return "node"


def _node_test_cmd(root):
    return ["node", "--import", "tsx", "--test"] if "tsx" in _deps(root) else ["node", "--test"]


def command_vars(root):
    pm = package_manager(root)
    npx = {"npm": "npx", "pnpm": "pnpm exec", "yarn": "yarn", "bun": "bunx"}[pm]
    runner = test_runner(root, _project_cfg(root))
    test = {"vitest": f"{npx} vitest run", "jest": f"{npx} jest"}.get(runner) or " ".join(_node_test_cmd(root))
    return {"pm": pm, "npx": npx, "test": test}


def _project_cfg(root):
    try:
        return json.loads((Path(root) / ".harness/config.json").read_text())
    except (OSError, ValueError):
        return {}


def _bin(root, name):
    p = Path(root) / "node_modules/.bin" / name
    return str(p) if p.exists() else None


def _rel(root, path):
    return os.path.relpath(os.path.realpath(os.path.join(root, path)), os.path.realpath(root))


# ── 포맷 · 린트 · 타입 ────────────────────────────────────

def _has_prettier_config(root):
    root = Path(root)
    names = [".prettierrc", ".prettierrc.json", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.js", ".prettierrc.cjs",
             ".prettierrc.mjs", ".prettierrc.toml", "prettier.config.js", "prettier.config.cjs", "prettier.config.mjs",
             "prettier.config.ts"]
    return any((root / n).exists() for n in names) or "prettier" in _package_json(root)


def _has_eslint_config(root):
    root = Path(root)
    return any(root.glob("eslint.config.*")) or any(root.glob(".eslintrc*")) or "eslintConfig" in _package_json(root)


def lint(ctx, paths):
    root = ctx.root
    files = [p for p in paths if _is_code(p) and (root / p).is_file()]
    if not files or not (root / "package.json").exists():
        return
    if not (root / "node_modules").exists():
        print("node_modules 가 없어(패키지 설치 전) 포맷 · 린트 · 타입 검사를 건너뜀 (CI 에서 검사)", file=sys.stderr)
        return

    prettier = _bin(root, "prettier")
    if prettier and _has_prettier_config(root):
        r = subprocess.run([prettier, "--check", *files], cwd=root, capture_output=True, text=True)
        for line in (r.stdout + r.stderr).splitlines():
            m = re.match(r"\[warn\] (.+\.\w+)$", line.strip())
            if m and m.group(1) in files:
                ctx.report("prettier", m.group(1), 1, "포맷이 다르다 → npx prettier --write <파일>", RULE)

    eslint = _bin(root, "eslint")
    if eslint and _has_eslint_config(root):
        r = subprocess.run([eslint, "--format", "json", "--no-warn-ignored", *files], cwd=root, capture_output=True, text=True)
        if r.returncode != 0 and "no-warn-ignored" in r.stderr:  # eslint 8 은 이 옵션이 없다
            r = subprocess.run([eslint, "--format", "json", *files], cwd=root, capture_output=True, text=True)
        try:
            results = json.loads(r.stdout or "[]")
        except ValueError:
            results = []
            print(f"eslint 결과를 읽지 못했다: {(r.stderr or r.stdout)[-500:]}", file=sys.stderr)
        for res in results:
            rel = _rel(root, res.get("filePath", ""))
            for msg in res.get("messages", []):
                if msg.get("severity") == 2:
                    ctx.report("eslint", rel, msg.get("line", 1),
                               f"{msg.get('ruleId') or 'parse'}: {msg.get('message', '')}", "eslint 설정")

    node = ctx.cfg.get("node") or {}
    tsc = _bin(root, "tsc")
    if node.get("typecheck", True) and tsc and (root / "tsconfig.json").exists() and any(f.endswith(TS_EXT) for f in files):
        r = subprocess.run([tsc, "--noEmit", "-p", "tsconfig.json", "--pretty", "false"], cwd=root, capture_output=True, text=True)
        changed = set(files)
        for line in r.stdout.splitlines():
            m = re.match(r"(.+?)\((\d+),\d+\): error (TS\d+): (.*)", line)
            if m and _rel(root, m.group(1)) in changed:  # 이미 있던 다른 파일의 오류는 세지 않는다
                ctx.report("tsc", _rel(root, m.group(1)), m.group(2), f"{m.group(3)}: {m.group(4)}", "tsconfig.json")


# ── init ──────────────────────────────────────────────────

def init_config(root):
    root = Path(root)
    out = {}
    if (root / "src").is_dir():
        out["source_dirs"] = ["src/"]
    tests = [f"{d}/" for d in ("test", "tests") if (root / d).is_dir()]
    if tests:
        out["test_dirs"] = tests
    return out


# ── TDD Guard 연결 (scripts/tdd.py) ─────────────────────────

def test_for(src):
    """src/a/b.ts → src/a/b.test.ts (같은 폴더에 두는 짝). test/ 아래 테스트는 import 로 연결한다."""
    if not _is_code(src) or is_test(src):
        return None
    stem, ext = os.path.splitext(src)
    return f"{stem}.test{ext}"


def import_keys(root, src):
    """테스트가 src 를 import 했는지 찾을 문자열 — 확장자 없는 경로 뒤에 따옴표 (상대 경로 · @/ 별칭 · .js 확장자 import 모두)."""
    stem = os.path.splitext(src)[0]
    if stem.endswith("/index"):
        stem = stem[: -len("/index")]
    bases = {stem}
    if stem.startswith("src/"):
        inner = stem[len("src/"):]
        bases.add(f"/{inner}" if "/" in inner else f"@/{inner}")
    keys = [src]
    for b in sorted(bases):
        for ext in ("", ".js", ".ts", ".mjs"):
            keys += [f"{b}{ext}'", f'{b}{ext}"']
    return keys


def prepare(root):
    """tdd ci — 변경 전 코드 worktree 에서 테스트를 돌릴 수 있게 프로젝트의 node_modules 를 연결한다 (없으면 설치)."""
    root = Path(root)
    if (root / "node_modules").exists():
        return
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from lib import ROOT
    except ImportError:
        ROOT = None
    if ROOT and (Path(ROOT) / "node_modules").is_dir():
        (root / "node_modules").symlink_to(Path(ROOT) / "node_modules")
        return
    pm = package_manager(root)
    cmd = {"npm": ["npm", "ci"], "pnpm": ["pnpm", "install", "--frozen-lockfile"], "yarn": ["yarn", "install", "--frozen-lockfile"],
           "bun": ["bun", "install", "--frozen-lockfile"]}[pm]
    subprocess.run(cmd, cwd=root, capture_output=True, text=True)


def _expand(root, targets):
    """폴더 · 빈 대상(전체)을 실행할 테스트 파일 목록으로 — node:test 용"""
    root = Path(root)
    out = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, text=True).stdout.splitlines()
    candidates = [f for f in out if is_test(f) and not GENERATED.search(f)]
    if not targets:
        picked = candidates
    else:
        picked = []
        for t in targets:
            t = _rel(root, t)
            if (root / t).is_file():
                picked.append(t)
            else:
                picked += [f for f in candidates if f.startswith(t.rstrip("/") + "/")]
    return [f for f in dict.fromkeys(picked) if has_tests((root / f).read_text(errors="ignore"))]


def parse_json_report(root, data):
    """vitest · jest 의 JSON 보고서 → {테스트 파일: pass | fail | load_error}. 둘 다 jest 형식(testResults)이다."""
    results = {}
    for suite in data.get("testResults", []):
        rel = _rel(root, suite.get("name") or suite.get("testFilePath") or "")
        assertions = suite.get("assertionResults") or suite.get("testResults") or []
        failed = [a for a in assertions if a.get("status") == "failed"]
        if suite.get("status") == "failed" and not failed:
            results[rel] = "load_error"  # 컴파일 · import 실패 — 테스트가 하나도 실행되지 않았다
            msg = (suite.get("message") or suite.get("failureMessage") or "").strip().splitlines()
            print(f"  ✗ {rel} — 로드 실패: {msg[0][:200] if msg else ''}")
        elif failed:
            results[rel] = "fail"
            for a in failed:
                first = ((a.get("failureMessages") or [""])[0].strip().splitlines() or [""])[0]
                print(f"  ✗ {rel} — {a.get('fullName') or a.get('title')}: {first[:200]}")
        else:
            results[rel] = "pass"
    return results


def run_tests(root, targets):
    root = Path(root)
    runner = test_runner(root, _project_cfg(root))
    if runner in ("vitest", "jest"):
        npx = command_vars(root)["npx"].split()
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.json"
            if runner == "vitest":
                cmd = [*npx, "vitest", "run", "--reporter=json", f"--outputFile={report}", *targets]
            else:
                cmd = [*npx, "jest", "--json", f"--outputFile={report}", *(["--runTestsByPath", *targets] if targets else [])]
            r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
            try:
                results = parse_json_report(root, json.loads(report.read_text()))
            except (OSError, ValueError):
                results = {}
        if not results and r.returncode != 0:
            print((r.stdout + r.stderr)[-2000:])
    else:
        results = {}
        for f in _expand(root, targets):
            r = subprocess.run([*_node_test_cmd(root), f], cwd=root, capture_output=True, text=True)
            results[f] = "pass" if r.returncode == 0 else "fail"
            if r.returncode != 0:
                tail = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-8:]
                print(f"  ✗ {f}\n" + "\n".join(f"      {l}" for l in tail))
    for suite, status in sorted(results.items()):
        print(f"  {'✓' if status == 'pass' else '✗'} {suite}: {status}")
    return results
