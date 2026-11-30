#!/usr/bin/env bash
# iOS 팩 fixture — 실제 Xcode 앱(new_app.py 골격)에 지금 하네스를 설치해 검사 · 테스트 · TDD Guard 가 맞게 통과 · 실패하는지 본다.
# 사용: bash tests/ios_fixture.sh   (macOS · Xcode · iPhone 시뮬레이터 필요. swiftformat · swiftlint 가 있으면 포맷 · 린트도 확인)
set -euo pipefail
TEMPLATE="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
APP="$WORK/fixture-ios"
H() { python3 .harness/core/scripts/harness.py "$@"; }
fail() { echo "❌ $*" >&2; exit 1; }
expect_fail() {  # <검사 출력에 있어야 할 규칙 ID…>
  local out; out="$(H verify 2>&1)" && fail "위반이 있는데 verify 가 통과했다"
  for id in "$@"; do grep -q "\[$id\]" <<<"$out" || { echo "$out"; fail "[$id] 를 잡지 못했다"; }; done
  echo "  ✓ 잡음: $*"
}
LINT=(); command -v swiftformat >/dev/null && LINT+=(swiftformat); command -v swiftlint >/dev/null && LINT+=(swiftlint-error)
echo "Xcode: $(xcodebuild -version | head -1) · 린트 도구: ${LINT[*]:-없음}"

mkdir -p "$APP" && cd "$APP"
git init -q -b main
git config user.name fixture && git config user.email fixture@example.com
mkdir -p .harness && cp -R "$TEMPLATE" .harness/core && rm -rf .harness/core/.git .harness/core/tests
python3 .harness/core/packs/ios/tools/new_app.py --name Fixture --org com.example >/dev/null
H init ios >/dev/null
grep -q '"source_dirs": \[' .harness/config.json || fail "init 이 source_dirs 를 추정하지 못했다"
cp .harness/core/packs/ios/templates/.swiftformat .harness/core/packs/ios/templates/.swiftlint.yml .
echo "1. new_app · init ios"

mkdir -p Fixture/Domain Fixture/Presentation
cat > Fixture/Domain/Greeting.swift <<'EOF'
func greeting(_ name: String) -> String {
  "Hello, \(name)"
}
EOF
mkdir -p FixtureTests/Domain
cat > FixtureTests/Domain/GreetingTests.swift <<'EOF'
import Testing
@testable import Fixture

@Suite struct GreetingTests {
  @Test func 이름을_넣으면_인사말을_만든다() {
    #expect(greeting("A") == "Hello, A")
  }
}
EOF
cat > .harness/rules/architecture.md <<'EOF'
---
description: 폴더 구조 · 계층 (fixture)
paths:
  - "Fixture/**"
---

# 아키텍처
EOF
python3 - <<'EOF'
import json
p = ".harness/config.json"; c = json.load(open(p))
c.update(design_done=True, layers=[{"files": "Fixture/Domain/**", "forbid": ["SwiftUI", "UIKit"],
                                    "message": "Domain 은 UI 프레임워크를 모른다"}])
json.dump(c, open(p, "w"), indent=2)
EOF
H sync >/dev/null
git add -A && git commit -q --no-verify -m "chore: fixture 골격"
echo "2. 골격 · 규칙 · layers"

H verify >/dev/null || { H verify; fail "깨끗한 골격에서 verify 실패"; }
echo "3. verify 통과 (변경 없음)"

cp Fixture/Domain/Greeting.swift "$WORK/greeting.bak"
printf 'import SwiftUI\nfunc greeting(_ name: String) -> String {\n    print(name)\n    return "Hello, \\(name)"\n}\n' > Fixture/Domain/Greeting.swift
expect_fail layer logging "${LINT[@]}"
cp "$WORK/greeting.bak" Fixture/Domain/Greeting.swift

printf 'import OSLog\n\nlet logger = Logger()\n\nfunc leak(accessToken: String) {\n  logger.debug("token=\\(accessToken)")\n}\n' > Fixture/Domain/Leak.swift
expect_fail sensitive-log
rm Fixture/Domain/Leak.swift

H verify >/dev/null || fail "원복 후 verify 실패"
echo "4. 위반 검출 · 원복 후 통과"

H test FixtureTests/Domain/GreetingTests.swift FixtureTests/FixtureTests.swift >/dev/null || { H test FixtureTests/; fail "harness test 실패"; }
echo "5. harness test 통과 (xcodebuild · xcresult)"

# ── TDD Guard (실제 xcodebuild test 로) ──
unset GITHUB_ACTIONS  # 여기부터는 로컬 개발을 흉내 낸다
python3 - <<'PY'
import json
p = ".harness/config.json"; c = json.load(open(p))
c["tdd"] = {"enabled": True, "paths": ["Fixture/Domain/**"]}
json.dump(c, open(p, "w"), indent=2)
PY
git add -A && git commit -q --no-verify -m "chore: TDD Guard 켜기"
BASE="$(git rev-parse HEAD)"
SRC=Fixture/Domain/Counter.swift
TEST=FixtureTests/Domain/CounterTests.swift
decision() { python3 -c 'import json,sys; print(json.dumps({"tool_name":"Write","tool_input":{"file_path":sys.argv[1]}}))' "$PWD/$1" \
  | python3 .harness/core/scripts/hooks/pre_tool.py | python3 -c 'import json,sys; d=sys.stdin.read(); print(json.loads(d)["hookSpecificOutput"]["permissionDecision"] if d.strip() else "allow")'; }
[ "$(decision $SRC)" = deny ] || fail "테스트 전 기능 코드 편집이 차단되지 않았다"
cat > $TEST <<'EOF'
import Testing
@testable import Fixture

@Suite struct CounterTests {
  @Test func 하나를_올리면_2가_된다() {
    #expect(increment(1) == 2)
  }
}
EOF
out="$(H test $TEST 2>&1)" && fail "구현 전인데 테스트가 통과했다"
grep -q "load_error" <<<"$out" || { echo "$out"; fail "컴파일 실패가 load_error 로 기록되지 않았다"; }
[ "$(decision $SRC)" = allow ] || fail "RED 확인 후에도 편집이 차단됐다"
printf 'func increment(_ value: Int) -> Int {\n  value\n}\n' > $SRC
H verify >/dev/null 2>&1 && fail "컴파일 실패 RED 만으로 verify 가 통과했다"
out="$(H test $TEST 2>&1)" && fail "골격인데 테스트가 통과했다"
grep -q "$TEST: fail" <<<"$out" || { echo "$out"; fail "동작 실패가 fail 로 기록되지 않았다"; }
printf 'func increment(_ value: Int) -> Int {\n  value + 1\n}\n' > $SRC
H test $TEST >/dev/null || { H test $TEST; fail "구현 후 테스트가 실패했다"; }
H verify >/dev/null || { H verify; fail "RED → GREEN 후 verify 실패"; }
git add -A && git commit -q -m "feat: 카운터" || fail "RED → GREEN 후 커밋이 막혔다"
[ "$(decision $SRC)" = deny ] || fail "커밋 후에도 이전 RED 로 편집이 허용됐다"
H tdd ci --base "$BASE" >/dev/null || { H tdd ci --base "$BASE"; fail "CI RED 재현 실패"; }
echo "6. TDD Guard: 차단 → 컴파일 RED → 골격 → behavior RED → GREEN → verify · 커밋 → 재잠금 → CI RED 재현"

python3 .harness/core/packs/ios/tools/xctest.py --all >/dev/null || { python3 .harness/core/packs/ios/tools/xctest.py --all; fail "--all 실패"; }
echo "7. 전체 테스트 (CI 와 같은 명령) 통과"

# ── 표시 이름 스위트 · 헬퍼 파일 ──
cat > FixtureTests/Domain/NamedTests.swift <<'EOF'
import Testing
@testable import Fixture

@Suite("표시 이름이 있는 스위트") struct NamedTests {
  @Test("표시 이름이 있는 테스트") func 실패한다() {
    #expect(increment(1) == 3)
  }
}
EOF
mkdir -p FixtureTests/Mocks
printf '@testable import Fixture\n\nstruct CounterStub {\n  let value = increment(0)\n}\n' > FixtureTests/Mocks/CounterStub.swift
out="$(H test FixtureTests/Domain/NamedTests.swift FixtureTests/Mocks/CounterStub.swift 2>&1)" && fail "실패하는 표시 이름 스위트가 통과했다"
grep -q "NamedTests.swift: fail" <<<"$out" || { echo "$out"; fail "표시 이름 스위트의 실패가 fail 로 기록되지 않았다"; }
grep -q "CounterStub.swift: " <<<"$out" && { echo "$out"; fail "헬퍼 파일에 결과가 남았다 (가짜 RED)"; }
rm -rf FixtureTests/Domain/NamedTests.swift FixtureTests/Mocks
echo "8. 표시 이름 스위트 → fail · 헬퍼 파일 → 결과 없음"

# ── 예전 방식(파일마다 등록) 테스트 타깃 ──
python3 - <<'PY'
p = "Fixture.xcodeproj/project.pbxproj"; t = open(p).read()
old = "isa = PBXFileSystemSynchronizedRootGroup;\n\t\t\tpath = FixtureTests;"
assert old in t
t = t.replace(old, "isa = PBXGroup;\n\t\t\tchildren = (\n\t\t\t);\n\t\t\tpath = FixtureTests;")
open(p, "w").write(t)
PY
python3 - <<'PY'
# 테스트 타깃의 fileSystemSynchronizedGroups 참조를 지운다 (그룹이 PBXGroup 이 됐다)
import re
p = "Fixture.xcodeproj/project.pbxproj"; t = open(p).read()
t = re.sub(r"\t\t\tfileSystemSynchronizedGroups = \(\n\t\t\t\t\w{24} /\* FixtureTests \*/,\n\t\t\t\);\n", "", t)
open(p, "w").write(t)
PY
python3 .harness/core/packs/ios/tools/add_test_file.py FixtureTests/FixtureTests.swift FixtureTests/Domain/GreetingTests.swift FixtureTests/Domain/CounterTests.swift >/dev/null
git add -A && git commit -q --no-verify -m "chore: 테스트 타깃을 예전 방식으로"
CLASSIC_BASE="$(git rev-parse HEAD)"
cat > FixtureTests/Domain/DoubleTests.swift <<'EOF'
import Testing
@testable import Fixture

@Suite struct DoubleTests {
  @Test func 두_배를_만든다() {
    #expect(double(2) == 4)
  }
}
EOF
out="$(H verify 2>&1)" && fail "등록 안 된 테스트 파일이 있는데 verify 가 통과했다"
grep -q "\[test-registration\] FixtureTests/Domain/DoubleTests.swift" <<<"$out" || { echo "$out"; fail "[test-registration] 를 잡지 못했다"; }
H run register-test FixtureTests/Domain/DoubleTests.swift >/dev/null
H test FixtureTests/Domain/DoubleTests.swift >/dev/null 2>&1 && fail "구현 전인데 테스트가 통과했다"
printf 'func double(_ value: Int) -> Int {\n  value\n}\n' > Fixture/Domain/Double.swift
out="$(H test FixtureTests/Domain/DoubleTests.swift 2>&1)" && fail "골격인데 테스트가 통과했다"
grep -q "DoubleTests.swift: fail" <<<"$out" || { echo "$out"; fail "등록한 테스트의 동작 실패가 fail 로 기록되지 않았다"; }
printf 'func double(_ value: Int) -> Int {\n  value * 2\n}\n' > Fixture/Domain/Double.swift
H test FixtureTests/Domain/DoubleTests.swift >/dev/null || { H test FixtureTests/Domain/DoubleTests.swift; fail "등록 후 테스트가 실행 · 통과하지 않았다"; }
H verify >/dev/null || { H verify; fail "등록 · GREEN 후 verify 실패"; }
git add -A && git commit -q -m "feat: 두 배" || fail "예전 방식 타깃에서 커밋이 막혔다"
H tdd ci --base "$CLASSIC_BASE" >/dev/null || { H tdd ci --base "$CLASSIC_BASE"; fail "예전 방식 타깃의 CI RED 재현 실패"; }
# 변경 전 코드에서도 통과하는 새 테스트 — 변경 전 worktree 에 등록하지 않으면 "실행 안 됨 = load_error" 가 가짜 RED 가 된다
SNEAK_BASE="$(git rev-parse HEAD)"
cat > FixtureTests/Domain/DoubleZeroTests.swift <<'EOF'
import Testing
@testable import Fixture

@Suite struct DoubleZeroTests {
  @Test func 영의_두_배는_영이다() {
    #expect(double(0) == 0)
  }
}
EOF
H run register-test FixtureTests/Domain/DoubleZeroTests.swift >/dev/null
printf 'func double(_ value: Int) -> Int {\n  value + value\n}\n' > Fixture/Domain/Double.swift
git add -A && git commit -q --no-verify -m "refactor: 두 배 (테스트 먼저 없이)"
H tdd ci --base "$SNEAK_BASE" >/dev/null 2>&1 && { H tdd ci --base "$SNEAK_BASE"; fail "변경 전에도 통과하는 테스트로 CI RED 재현이 통과했다"; }
echo "9. 예전 방식 타깃: 등록 누락 검출 → register-test → RED → GREEN → 커밋 → CI RED 재현 · 변경 전에도 통과하는 테스트 거부"
echo "✓ iOS 팩 fixture 통과 ($(xcodebuild -version | head -1))"
