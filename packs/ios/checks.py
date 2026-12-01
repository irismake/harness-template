"""
iOS 팩 검사 — check_code.py 가 불러 쓴다.

  check(ctx)       추가된 줄에서 규칙 위반 찾기   logging · sensitive-log · test-registration · config-literal(켰을 때)
  lint(ctx, paths) 바뀐 앱 소스에 SwiftFormat --lint · SwiftLint (프로젝트 설정 파일을 그대로, 도구가 없으면 건너뜀)
  post_edit_match  Claude 편집 직후 훅이 검사할 파일인지
  init_config      harness init 이 새 config.json 에 넣을 값 (루트의 .xcodeproj 로 source_dirs · test_dirs 추정)

  TDD Guard 연결 (scripts/tdd.py): is_test · has_tests · test_for · import_keys · run_tests (tools/xctest.py)

ctx: added {경로: [(줄번호, 내용)]} · new {새 파일} · root · cfg · report(rule, path, line, message, doc) · is_comment(text)
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import xctest  # noqa: E402

RULE = ".harness/core/packs/ios/rules/swift.md"
TESTING_RULE = ".harness/core/packs/ios/rules/testing.md"
GENERATED = re.compile(r"(\.generated\.swift$|(^|/)Generated/|(^|/)DerivedSources/)")

PRINT_RE = re.compile(r"(?<![\w.])(?<!func )(print|debugPrint|dump|NSLog)\(")  # func print( 같은 선언은 제외
LOG_CALL_RE = re.compile(r"(\b\w*[Ll]ogger\.(debug|info|notice|warning|error|fault|trace|critical|log)"
                         r"|(?<![\w.])(os_log|NSLog|print|debugPrint|dump))\(")
INTERP_RE = re.compile(r"\\\(((?:[^()]|\([^()]*\))*)\)")
SENSITIVE_RE = re.compile(r"(?i)(token|password|passwd|secret|authorization|cookie|credential|api_?key|refresh|session_?id)")
# OSLog 가 기기 로그에서 값을 가리는 보간 · 상태만 남기는 표현은 허용한다
MASKED_RE = re.compile(r"privacy:\s*\.(private|sensitive)|\.count\b|\.isEmpty\b|!= nil|== nil")

# config-literal — 설정 값(타임아웃 등)을 상수 한 곳에 두고 코드 · 테스트가 같은 상수를 참조하는지 (config_literals.enabled)
DURATION_RE = re.compile(r"(?<![\w])\.?(seconds|milliseconds|microseconds|nanoseconds)\(\s*\d"
                         r"|(?i:\b\w*(timeout|interval|delay|debounce|throttle)\w*)\s*[:=]\s*\d")
# 상수 선언 = static let (타입 안) 또는 파일 최상위 let — 함수 안 지역 let 은 상수 한 곳이 아니다
CONST_DECL_RE = re.compile(r"^(?:\s*(?:@\w+\s+)*(?:(?:public|internal|private|fileprivate|nonisolated)\s+)*static\s+"
                           r"|(?:(?:public|internal|private|fileprivate|nonisolated)\s+)*)let\s+\w+\s*(?::[^=]+)?=")
EXPECT_LITERAL_RE = re.compile(r"(?:XCTAssertEqual\(\s*([^,]*?),\s*|#expect\(\s*([^=]*?)\s*==\s*)"
                               r"(?:\.?(?:seconds|milliseconds)\(|Duration\.|\d)")
CONFIG_NAME_RE = re.compile(r"(?i)timeout|interval|delay|debounce|throttle|ttl|expir")


def is_test(path):
    return xctest.is_test_file(path)


def has_tests(text):
    """XCTestCase · @Suite · @Test 가 없는 테스트 타깃 파일은 헬퍼 — `xctest.run` 이 결과 없이 건너뛴다.
    표시는 있는데 스위트를 못 찾는 파일은 load_error 로 남으므로 테스트로 본다."""
    return bool(xctest.TEST_MARK_RE.search(text))


def _is_source(ctx, path):
    if not path.endswith(".swift") or GENERATED.search(path) or is_test(path):
        return False
    dirs = tuple(ctx.cfg.get("source_dirs", []))
    return path.startswith(dirs) if dirs else True


def _config_literals(ctx, path, lines):
    if is_test(path):
        text = (ctx.root / path).read_text(errors="ignore")
        added = {no for no, _ in lines}
        for m in EXPECT_LITERAL_RE.finditer(text):
            if not CONFIG_NAME_RE.search(m.group(1) or m.group(2) or ""):
                continue  # 동작 결과 비교는 기대값을 직접 적는다
            no = text.count("\n", 0, m.end()) + 1
            if no in added:
                ctx.report("config-literal", path, no,
                           "설정 값은 코드와 같은 상수를 참조해 비교한다 (값을 두 곳에 적지 않는다)", TESTING_RULE)
    elif _is_source(ctx, path):
        for no, text in lines:
            if not ctx.is_comment(text) and DURATION_RE.search(text) and not CONST_DECL_RE.match(text):
                ctx.report("config-literal", path, no,
                           "설정 값은 상수(예: enum <영역>Constants { static let … })로 두고 그 상수를 쓴다", RULE)


def _pbxprojs(root):
    return [p / "project.pbxproj" for p in sorted(Path(root).glob("*.xcodeproj")) if (p / "project.pbxproj").is_file()]


def _registration(ctx):
    projects = [p.read_text(errors="ignore") for p in _pbxprojs(ctx.root)]
    if not projects:
        return  # Swift Package 등 — 등록이 필요 없다
    synced = {g for text in projects for g in xctest.synchronized_paths(text)}
    for path in sorted(ctx.new):
        if not (path.endswith(".swift") and is_test(path)):
            continue
        parts = Path(path).parts
        if any("/".join(parts[:i]) in synced for i in range(1, len(parts))):
            continue
        name = parts[-1]
        if not any(f"/* {name} in Sources */" in text for text in projects):
            ctx.report("test-registration", path, 1,
                       "테스트 타깃에 등록되지 않아 실행되지 않는다 → python3 .harness/core/packs/ios/tools/add_test_file.py " + path,
                       TESTING_RULE)


def check(ctx):
    config_literals = (ctx.cfg.get("config_literals") or {}).get("enabled")
    for path, lines in sorted(ctx.added.items()):
        if not path.endswith(".swift") or GENERATED.search(path):
            continue
        if config_literals:
            _config_literals(ctx, path, lines)
        if not _is_source(ctx, path):
            continue
        for no, text in lines:
            if ctx.is_comment(text):
                continue
            if PRINT_RE.search(text):
                ctx.report("logging", path, no, "print · debugPrint · dump · NSLog 대신 OSLog Logger 를 쓴다", RULE)
            if LOG_CALL_RE.search(text) and any(SENSITIVE_RE.search(e) and not MASKED_RE.search(e)
                                                for e in INTERP_RE.findall(text)):
                ctx.report("sensitive-log", path, no,
                           "토큰 · 비밀번호 등 인증 정보를 로그에 넣지 않는다 (있음/없음 · 길이 같은 상태만, 꼭 필요하면 privacy: .private)", RULE)
    _registration(ctx)


def post_edit_match(path):
    return path.endswith(".swift") and not GENERATED.search(path)


# ── 포맷 · 린트 ────────────────────────────────────────────

def _lint_files(ctx, paths):
    ios = ctx.cfg.get("ios") or {}
    dirs = tuple(ios.get("lint_dirs") or ctx.cfg.get("source_dirs") or [])
    return [p for p in paths if p.endswith(".swift") and not GENERATED.search(p) and not is_test(p)
            and (p.startswith(dirs) if dirs else True) and (ctx.root / p).is_file()]


def lint(ctx, paths):
    files = _lint_files(ctx, paths)
    if not files:
        return
    root, ios = ctx.root, ctx.cfg.get("ios") or {}
    if shutil.which("swiftformat"):
        # 경로를 옵션보다 앞에 둔다 (swiftformat 0.60 은 `--lint` 뒤 경로가 여럿이면 값으로 잘못 읽는다)
        cmd = ["swiftformat", *files, "--lint", "--cache", "ignore"]
        if ios.get("swiftformat_config"):
            cmd += ["--config", ios["swiftformat_config"]]
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
        if r.returncode != 0:
            for line in (r.stdout + r.stderr).splitlines():
                m = re.match(r"(.+?):(\d+):(?:\d+:)? (?:warning|error): (.*)", line)
                if m:
                    ctx.report("swiftformat", os.path.relpath(os.path.realpath(m.group(1)), os.path.realpath(root)),
                               m.group(2), f"{m.group(3)} → swiftformat <파일>", RULE)
    else:
        print("swiftformat 이 없어 포맷 검사를 건너뜀 (CI 에서 검사)", file=sys.stderr)
    if shutil.which("swiftlint"):
        cmd = ["swiftlint", "lint", "--quiet", "--no-cache", "--reporter", "xcode"]
        config = ios.get("swiftlint_config") or (".swiftlint.yml" if (root / ".swiftlint.yml").exists() else None)
        if config:
            cmd += ["--config", config]
        r = subprocess.run([*cmd, *files], cwd=root, capture_output=True, text=True)
        levels = ("error", "warning") if ios.get("swiftlint_warnings") else ("error",)
        for line in r.stdout.splitlines():
            m = re.match(r"(.+?):(\d+):(?:\d+:)? (error|warning): (.*)", line)
            if m and m.group(3) in levels:
                ctx.report(f"swiftlint-{m.group(3)}", os.path.relpath(os.path.realpath(m.group(1)), os.path.realpath(root)),
                           m.group(2), m.group(4), config or ".swiftlint.yml")
    else:
        print("swiftlint 이 없어 린트를 건너뜀 (CI 에서 검사)", file=sys.stderr)


# ── init ──────────────────────────────────────────────────

def init_config(root):
    """루트의 .xcodeproj 하나로 앱 · 테스트 폴더를 추정한다 (없으면 설계 · 골격 생성 때 채운다)."""
    projects = sorted(Path(root).glob("*.xcodeproj"))
    if len(projects) != 1:
        return {}
    name = projects[0].stem
    out = {}
    if (Path(root) / name).is_dir():
        out["source_dirs"] = [f"{name}/"]
    tests = sorted(f"{p.name}/" for p in Path(root).iterdir() if p.is_dir() and p.name.startswith(name) and p.name.endswith("Tests"))
    if tests:
        out["test_dirs"] = tests
    return out


# ── TDD Guard 연결 (scripts/tdd.py) ─────────────────────────

def test_for(src):
    """App/a/Foo.swift → AppTests/a/FooTests.swift (규칙상 짝)"""
    parts = Path(src).parts
    if len(parts) < 2 or not src.endswith(".swift") or is_test(src):
        return None
    return "/".join([parts[0] + "Tests", *parts[1:-1], Path(src).stem + "Tests.swift"])


DECL_RE = re.compile(r"^(?:@\w+(?:\([^)\n]*\))?\s+)*(?:(?:public|internal|final|open|nonisolated)\s+)*"
                     r"(?:struct|class|actor|enum|protocol)\s+(\w+)", re.M)


def import_keys(root, src):
    """테스트가 src 를 쓰는지 찾을 문자열 — Swift 는 파일을 import 하지 않으므로 src 가 선언한 최상위 타입 이름.
    private · fileprivate 타입 · 3글자 미만 이름은 뺀다. extension 대상(Date · String 등 남의 타입)도 빼서,
    extension 만 있는 파일은 짝 경로(test_for)로만 연결한다 — 대상 이름이 든 테스트 전부와 연결되지 않게."""
    try:
        text = (Path(root) / src).read_text(errors="ignore")
    except OSError:
        return [src]
    names = [n for n in dict.fromkeys(DECL_RE.findall(text)) if len(n) >= 3]
    return names or [src]


def prepare(root):
    """tdd ci — 변경 전 worktree 에 얹은 새 테스트 파일을 그 worktree 의 pbxproj 에 등록한다.
    폴더 동기화가 아닌 테스트 타깃은 등록하지 않으면 스위트가 실행되지 않아 늘 load_error(= RED)로 보인다."""
    import add_test_file
    root = Path(root)
    projects = _pbxprojs(root)
    if len(projects) != 1:
        return
    synced = xctest.synchronized_paths(projects[0].read_text(errors="ignore"))
    out = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "*.swift"],
                         capture_output=True, text=True).stdout.splitlines()
    for f in (f for f in out if is_test(f) and Path(f).parts[0] not in synced):
        try:  # 등록할 수 없는 파일(타깃 · 그룹 이름이 첫 폴더와 다름 등)은 경고만 — TDD 판정은 계속한다
            add_test_file.register(root, [f])
        except SystemExit as e:
            print(f"  ⚠️ 변경 전 코드에 {f} 를 등록하지 못했다: {e}")


def run_tests(root, targets):
    return xctest.run(root, targets, run_all=not targets)
