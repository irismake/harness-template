#!/usr/bin/env python3
"""
XCTest · Swift Testing 실행기 — `harness test` (TDD Guard 기록) · CI 가 같이 쓴다.

사용 (프로젝트 루트에서):
  python3 .harness/core/packs/ios/tools/xctest.py AppTests/FooTests.swift [AppTests/Bar/ ...]   # 파일 · 폴더
  python3 .harness/core/packs/ios/tools/xctest.py --all                                          # scheme 의 테스트 전체 (CI)

동작
  1. 테스트 파일에서 스위트 이름(XCTestCase 하위 클래스 · @Suite · @Test 를 가진 타입)을 찾아
     `xcodebuild test -only-testing:<테스트 타깃>/<스위트>` 로 실행한다. 테스트 타깃 = 파일 경로의 첫 폴더.
  2. 결과 번들(xcresult)을 `xcresulttool` 로 읽어 파일별 pass · fail · load_error 로 정리한다.
     빌드(컴파일)가 실패하면 대상 파일 전부 load_error — Swift 는 테스트 타깃 단위로 컴파일된다.

설정 (.harness/config.json "ios", 모두 생략 가능 — 없으면 자동으로 찾는다)
  project | workspace   루트의 .xcworkspace(있으면) → .xcodeproj 하나
  scheme                프로젝트 이름과 같은 scheme → 첫 scheme
  destination           예: "platform=iOS Simulator,name=iPhone 16" (기본: 사용 가능한 iPhone 시뮬레이터 중 최신 iOS)
  test_flags            xcodebuild 에 더 넘길 인자 (예: ["-testPlan", "Unit"])

최상위 `@Test func` (타입 밖 함수)는 파일 → 스위트 연결이 안 된다. 테스트는 `@Suite struct` · `XCTestCase` 안에 둔다.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

# 최상위 타입만 (들여쓴 중첩 타입은 바깥 스위트와 함께 실행된다). private · fileprivate 헬퍼는 스위트가 아니다
TYPE_RE = re.compile(r"^(?:@\w+(?:\([^)\n]*\))?\s+)*(?:(?:public|internal|final|open)\s+)*"
                     r"(?:struct|class|actor|enum)\s+(\w+)", re.M)
TEST_MARK_RE = re.compile(r"\bXCTestCase\b|@Test\b|@Suite\b")
TEST_FILE_RE = re.compile(r"(^|/)[^/]*Tests/.+\.swift$")
SYNC_OBJ_RE = re.compile(r"^\t\t\w{24}(?: /\*.*?\*/)? = \{\n(.*?)\n\t\t\};$", re.M | re.S)
SYNC_PATH_RE = re.compile(r"^\t\t\tpath = \"?([^\";]+)\"?;$", re.M)


def synchronized_paths(pbxproj_text):
    """폴더 동기화(PBXFileSystemSynchronizedRootGroup) 그룹의 path 들 — 객체 블록 단위로 읽는다
    (path 앞에 explicitFileTypes = { … } 같은 중첩 블록이 있어도 된다)."""
    out = set()
    for m in SYNC_OBJ_RE.finditer(pbxproj_text):
        body = m.group(1)
        if "isa = PBXFileSystemSynchronizedRootGroup;" in body and (p := SYNC_PATH_RE.search(body)):
            out.add(p.group(1))
    return out


def is_test_file(rel):
    return bool(TEST_FILE_RE.search(rel))


def _cfg(root):
    try:
        return (json.loads((Path(root) / ".harness/config.json").read_text()).get("ios") or {})
    except (OSError, ValueError):
        return {}


# ── 프로젝트 · scheme · 시뮬레이터 ─────────────────────────

def container(root, cfg):
    root = Path(root)
    if cfg.get("workspace"):
        return ["-workspace", cfg["workspace"]]
    if cfg.get("project"):
        return ["-project", cfg["project"]]
    ws = sorted(p.name for p in root.glob("*.xcworkspace"))
    if len(ws) == 1:
        return ["-workspace", ws[0]]
    projects = sorted(p.name for p in root.glob("*.xcodeproj"))
    if len(projects) == 1:
        return ["-project", projects[0]]
    if not projects:
        raise SystemExit("루트에 .xcodeproj 가 없다 — config.json ios.project 로 지정한다")
    raise SystemExit(f".xcodeproj 가 여러 개다 ({', '.join(projects)}) — config.json ios.project 로 지정한다")


def scheme(root, cfg, where):
    if cfg.get("scheme"):
        return cfg["scheme"]
    stem = Path(where[1]).stem
    r = subprocess.run(["xcodebuild", "-list", "-json", *where], cwd=root, capture_output=True, text=True)
    try:
        info = json.loads(r.stdout)
        schemes = (info.get("project") or info.get("workspace") or {}).get("schemes", [])
    except ValueError:
        schemes = []
    if stem in schemes or not schemes:
        return stem
    return schemes[0]


def _version(runtime):
    m = re.search(r"iOS-(\d+)-(\d+)", runtime)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def destination(cfg):
    if cfg.get("destination"):
        return cfg["destination"]
    if os.environ.get("IOS_DESTINATION"):
        return os.environ["IOS_DESTINATION"]
    r = subprocess.run(["xcrun", "simctl", "list", "devices", "available", "-j"], capture_output=True, text=True)
    try:
        devices = json.loads(r.stdout)["devices"]
    except (ValueError, KeyError):
        raise SystemExit("시뮬레이터 목록을 읽지 못했다 (Xcode · xcrun 확인)")
    phones = [(_version(rt), d.get("state") == "Booted", d["udid"]) for rt, ds in devices.items() if "iOS" in rt
              for d in ds if d.get("name", "").startswith("iPhone")]
    if not phones:
        raise SystemExit("사용 가능한 iPhone 시뮬레이터가 없다 — Xcode > Settings > Components 에서 설치한다")
    phones.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return f"id={phones[0][2]}"


# ── 파일 ↔ 스위트 ─────────────────────────────────────────

def suites_in(text):
    if not TEST_MARK_RE.search(text):
        return []
    return list(dict.fromkeys(TYPE_RE.findall(text)))


def expand(root, targets):
    """파일 · 폴더 → 테스트 파일 목록 (루트 기준 상대 경로)"""
    root = Path(root)
    out = []
    for t in targets:
        p = (root / t)
        if p.is_dir():
            out += sorted(os.path.relpath(f, root) for f in p.rglob("*.swift"))
        else:
            out.append(os.path.relpath(p, root) if p.is_absolute() else t)
    return [f for f in dict.fromkeys(out) if is_test_file(f)]


def all_test_files(root):
    root = Path(root)
    r = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "*.swift"],
                       capture_output=True, text=True)
    return [f for f in r.stdout.splitlines() if is_test_file(f)]


# ── 결과 ──────────────────────────────────────────────────

def _json(args, root):
    r = subprocess.run(["xcrun", "xcresulttool", "get", *args], cwd=root, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def outcomes(bundle, root):
    """{(테스트 타깃, 스위트): (pass|fail, [실패 메시지])}"""
    data = _json(["test-results", "tests", "--path", str(bundle)], root)
    out = {}

    def fails(node):
        msgs = []
        for c in node.get("children", []):
            if c.get("nodeType") == "Failure Message":
                msgs.append(c.get("name", ""))
            msgs += fails(c)
        return msgs

    def walk(node, target):
        kind = node.get("nodeType")
        if kind in ("Unit test bundle", "UI test bundle"):
            target = node.get("name")
        if kind == "Test Suite" and target:
            result = node.get("result")
            status = "pass" if result in ("Passed", "Skipped", "Expected Failure") else "fail"
            # name 은 표시 이름일 수 있다 (@Suite("…")) — 타입 이름은 nodeIdentifierURL 의 마지막 부분
            url = node.get("nodeIdentifierURL") or ""
            suite = unquote(url.rstrip("/").rsplit("/", 1)[-1]) if url else node.get("name")
            out[(target, suite)] = (status, fails(node))
            return
        for c in node.get("children", []):
            walk(c, target)

    for n in data.get("testNodes", []):
        walk(n, None)
    return out


def build_errors(bundle, root):
    data = _json(["build-results", "--path", str(bundle)], root)
    errs = []
    for e in data.get("errors", []):
        url = e.get("sourceURL", "")
        where = ""
        if url.startswith("file://"):
            path = url[len("file://"):].split("#", 1)[0]
            m = re.search(r"StartingLineNumber=(\d+)", url)
            where = f"{os.path.relpath(os.path.realpath(path), os.path.realpath(root))}:{int(m.group(1)) + 1 if m else 1}: "
        if e.get("message") != "Testing cancelled because the build failed.":
            errs.append(where + e.get("message", ""))
    return errs


def run(root, targets, run_all=False):
    root = Path(root)
    cfg = _cfg(root)
    files = all_test_files(root) if run_all else expand(root, targets)
    if not run_all and not files:
        print("테스트 파일이 없다 (경로는 <테스트 타깃>/... 의 .swift — 예: AppTests/FooTests.swift)")
        return {}
    plan, results = {}, {}
    for f in files:
        names = suites_in((root / f).read_text(errors="ignore")) if (root / f).is_file() else []
        target = Path(f).parts[0] if not f.startswith("Tests/") else "Tests"
        if not names and not run_all and TEST_MARK_RE.search((root / f).read_text(errors="ignore") if (root / f).is_file() else ""):
            results[f] = "load_error"  # 테스트는 있는데 스위트를 못 찾았다 — 조용히 건너뛰지 않는다
            print(f"  ✗ {f} — @Test · XCTestCase 는 있는데 최상위 스위트 타입을 찾지 못했다 "
                  "(최상위 @Test 함수 · #if 안에서 들여쓴 타입은 지원하지 않는다 — 들여쓰지 않은 @Suite struct 로 감싼다)")
            continue
        if not names and not run_all:
            # 헬퍼(Mock · Stub · 픽스처)는 결과를 남기지 않는다 — load_error 로 남기면 TDD Guard 가 RED 로 본다
            print(f"  · {f} — 테스트 스위트가 없는 보조 파일이라 건너뜀 (XCTestCase · @Suite · @Test 를 가진 타입이 없다)")
        for n in names:
            plan[(target, n)] = f
    if not plan and not run_all:
        return results
    if not shutil.which("xcodebuild"):
        raise SystemExit("xcodebuild 가 없다 — Xcode 가 있는 macOS 에서 실행한다")

    where = container(root, cfg)
    tmp = Path(tempfile.mkdtemp(prefix="harness-xctest-"))
    bundle = tmp / "result.xcresult"
    cmd = ["xcodebuild", "test", *where, "-scheme", scheme(root, cfg, where), "-destination", destination(cfg),
           "-parallel-testing-enabled", "NO", "-resultBundlePath", str(bundle), *cfg.get("test_flags", [])]
    if not run_all:
        cmd += [f"-only-testing:{t}/{s}" for t, s in plan]
    print("$ " + " ".join(cmd[:8]) + (f" … ({len(plan)}개 스위트)" if not run_all else ""), flush=True)
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
        got = outcomes(bundle, root) if bundle.exists() else {}
        errors = build_errors(bundle, root) if bundle.exists() else []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if not got and r.returncode != 0:  # 빌드 실패 (테스트가 하나도 돌지 않았다)
        for e in errors[:10] or [l for l in (r.stdout + r.stderr).splitlines() if "error:" in l][:10]:
            print(f"  ✗ 빌드: {e}")
        if not errors and "error:" not in r.stdout + r.stderr:
            print((r.stdout + r.stderr)[-2000:])
        for f in set(plan.values()):
            results[f] = "load_error"
    else:
        if run_all:
            for (t, s) in got:
                plan.setdefault((t, s), next((f for f in files if Path(f).parts[0] == t
                                               and s in suites_in((root / f).read_text(errors="ignore"))), f"{t}/{s}"))
        for key, f in plan.items():
            status, msgs = got.get(key, (None, []))
            if status is None:
                continue  # 스위트가 실행되지 않았다 (중첩 타입 · 테스트 없는 보조 타입)
            if status == "fail":
                results[f] = "fail"
                for m in msgs[:5]:
                    print(f"  ✗ {f} — {key[1]}: {m}")
            else:
                results.setdefault(f, "pass")
        for f in set(plan.values()):
            if f not in results:
                results[f] = "load_error"
                print(f"  ✗ {f} — 스위트가 하나도 실행되지 않았다 (테스트 타깃에 포함됐는지 · scheme 의 Test 대상인지 확인)")
    for f, status in sorted(results.items()):
        print(f"  {'✓' if status == 'pass' else '✗'} {f}: {status}")
    return results


def main():
    args = sys.argv[1:]
    if not args or args in (["-h"], ["--help"]):
        print(__doc__)
        sys.exit(0 if args else 2)
    run_all = "--all" in args
    results = run(Path.cwd(), [a for a in args if a != "--all"], run_all=run_all)
    sys.exit(0 if results and all(v == "pass" for v in results.values()) else 1)


if __name__ == "__main__":
    main()
