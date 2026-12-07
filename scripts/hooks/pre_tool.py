#!/usr/bin/env python3
"""
Claude Code PreToolUse 훅. 위험한 명령 · 보호 파일 수정을 막고, 외부에 영향을 주는 동작은 사용자 승인을 요구한다.

  deny : 되돌리기 어렵거나 배포 · 서명 · Secret · 공유 하네스에 닿는 동작
  ask  : push · PR · CI/CD · 하네스 설정 변경 → 사용자 확인 창
  그 외: 통과 (Claude Code 의 일반 권한 설정을 따른다)

패턴 = 코어 기본값(lib.DEFAULTS) + 팩(pack.json) + 프로젝트(.harness/config.json) 의 "protected".
보호 브랜치 = config "protected_branches".
"""
import json
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import events  # noqa: E402
import guard  # noqa: E402
import tdd  # noqa: E402
import work  # noqa: E402
from lib import FORCE_PUSH_PATTERN, LOCAL_DIRS, ROOT, load_config  # noqa: E402

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
AGENT_TOOLS = {"Agent", "Task"}
ROLES = {"planner", "reviewer"}


def decide(decision, reason):
    events.record(decision, source="claude-pre-tool", reason=reason)
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": f"[하네스] {reason}",
    }}, ensure_ascii=False))
    sys.exit(0)


def lease_push_branches(command):
    """`--force-with-lease` 만 쓴 push 의 대상 브랜치 목록.
    push 가 아니거나 lease 가 없으면 None, 다른 강제 방법(--force · -f · +ref)이 섞이면 None,
    브랜치를 적지 않았으면 빈 목록 (현재 브랜치가 어디로 가는지 명령만으로 알 수 없다)."""
    branches = None
    for segment in re.split(r"[;&|]+", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        if "push" not in tokens or "git" not in tokens:
            continue
        rest = tokens[tokens.index("push") + 1:]
        flags = [t for t in rest if t.startswith("-")]
        if not any(f == "--force-with-lease" or f.startswith("--force-with-lease=") for f in flags):
            continue
        if any(f == "--force" or (not f.startswith("--") and "f" in f[1:]) for f in flags):
            return None
        refs = [t for t in rest if not t.startswith("-")][1:]  # 첫 인자는 remote
        if any(ref.startswith("+") for ref in refs):
            return None
        branches = (branches or []) + [ref.split(":")[-1].removeprefix("refs/heads/") for ref in refs]
    return branches


def pushes_protected_branch(command, protected):
    """`git push origin main` · `HEAD:main` 처럼 보호 브랜치를 대상으로 하는지."""
    for segment in re.split(r"[;&|]+", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        if "push" not in tokens or "git" not in tokens:
            continue
        args = [t for t in tokens[tokens.index("push") + 1:] if not t.startswith("-")]
        for ref in args[1:]:  # 첫 인자는 remote
            if ref.split(":")[-1].removeprefix("refs/heads/") in protected:
                return True
    return False


def main():
    data = json.load(sys.stdin)
    tool = data.get("tool_name")
    if tool not in WRITE_TOOLS | AGENT_TOOLS | {"Bash"}:
        sys.exit(0)  # 읽기 도구는 바로 통과
    tool_input = data.get("tool_input") or {}
    cfg = load_config()
    session = data.get("session_id")
    sub_role = data.get("agent_type") if data.get("agent_id") else None

    if sub_role in ROLES and tool in WRITE_TOOLS | {"Bash"}:  # Mutation Guard 사전 차단 (최선 노력)
        reason = guard.realtime(cfg, sub_role, tool, tool_input)
        if reason:
            decide("deny", reason)

    if tool in AGENT_TOOLS:
        role = tool_input.get("subagent_type")
        if role in ROLES:
            ok, msg = work.start_role(cfg, role, session)
            if not ok:
                decide("deny", msg)
        sys.exit(0)
    rules = cfg.get("protected", {})

    if tool == "Bash":
        tdd.bash_before(cfg, data.get("tool_use_id"))  # 실행 후 훅이 이 명령의 TDD 대상 변경을 찾는다
        command = tool_input.get("command", "")
        protected = set(cfg.get("protected_branches", []))
        if pushes_protected_branch(command, protected):
            decide("deny", f"보호 브랜치({' · '.join(sorted(protected))})에 직접 push 하지 않는다 — PR 로만")
        # git.force_push: "ask" — rebase 한 PR 브랜치 갱신(--force-with-lease + 브랜치 명시)만 강제 push 차단에서 빼고 묻는다.
        lease_branches = lease_push_branches(command) if cfg.get("git", {}).get("force_push") == "ask" else None
        if lease_branches == []:
            decide("deny", "강제 push 는 대상 브랜치를 적는다 — git push --force-with-lease origin <브랜치>")
        for pattern, reason in rules.get("bash_deny", []):
            if lease_branches and pattern == FORCE_PUSH_PATTERN:
                continue
            if re.search(pattern, command):
                decide("deny", reason)
        if lease_branches:
            decide("ask", f"강제 push(--force-with-lease) {' · '.join(lease_branches)} — rebase 한 PR 브랜치 갱신인지 확인")
        for pattern, reason in rules.get("bash_ask", []):
            if re.search(pattern, command):
                decide("ask", reason)
    elif tool in WRITE_TOOLS:
        path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        if not sub_role:
            _ensure_work(path, session)
        for pattern in rules.get("file_allow", []):
            if re.search(pattern, path):
                sys.exit(0)
        for pattern, reason in rules.get("file_deny", []):
            if re.search(pattern, path):
                decide("deny", reason)
        for pattern, reason in rules.get("file_ask", []):
            if re.search(pattern, path):
                decide("ask", reason)
        tdd_gate(cfg, path)
    sys.exit(0)


def _ensure_work(path, session):
    """프로젝트 파일을 고치기 시작하면 작업 구간을 자동으로 연다 (에이전트가 따로 부르지 않아도 된다)."""
    try:
        rel = Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return
    if not rel.startswith((*LOCAL_DIRS, ".harness/core/", ".git/")):
        work.ensure("claude", session)
        guard.note_main_write(rel)


def tdd_gate(cfg, path):
    """TDD Guard: 연결된 테스트의 RED 기록 없이 대상 기능 코드를 고치지 못하게 한다."""
    if not path or not tdd.enabled(cfg):
        return
    try:
        rel = Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return
    if not tdd.is_guarded(cfg, rel):
        return
    ok, tests, why = tdd.unlocked(cfg, rel)
    if ok:
        return
    hint = (f"연결된 테스트: {', '.join(tests)} — 실패하는 테스트를 쓰고 `.harness/core/harness test {tests[0]}` 로 RED 를 확인하세요."
            if tests else "이 파일을 import 하는 테스트를 먼저 쓰고 `.harness/core/harness test <테스트>` 로 RED 를 확인하세요.")
    decide("deny", f"[TDD Guard] {rel} 수정 차단 — {why}. {hint} (테스트로 고정할 동작이 없으면 사용자에게 `harness tdd skip` 승인을 요청)")


if __name__ == "__main__":
    main()
