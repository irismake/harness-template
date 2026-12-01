#!/usr/bin/env python3
"""
하네스 구성 검사 (단일 출처 · 진입점 · 서브모듈). 문제가 있으면 목록을 출력하고 exit 1.

사용: python3 .harness/core/scripts/check_rules.py   (또는 .harness/core/harness check-rules)

  1. .harness/config.json 이 있고 팩이 존재한다
  2. .claude/{rules,agents,skills} 링크가 원본과 일치한다 — 빠진 링크 · 끊긴 링크 · 사본 없음
  3. 다른 도구용 규칙 사본(.codex/rules · .cursor · .cursorrules)이 없다
  4. 규칙: description 이 있다. paths 없는 규칙은 always_loaded_rules 에 든 것만.
     프로젝트 규칙은 paths 중 하나 이상이 실제 파일에 맞는다 (경로 변경 감지)
  5. 역할: name(=파일명) · description · tools / 스킬: name(=폴더명) · description
  6. AGENTS.md 표가 원본에서 생성한 것과 같다 / CLAUDE.md 가 있다 / .claude/settings.json 의 하네스 훅이 이 버전과 같다
  7. 공유 하네스(.harness/core)를 프로젝트 안에서 고치지 않았다
고치는 방법: 대부분 `.harness/core/harness sync`
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import sync  # noqa: E402
from lib import CONFIG_PATH, CORE, HARNESS, ROOT, front_matter, git, glob_regex, load_config, pack_dir, tracked_files  # noqa: E402

FORBIDDEN_COPIES = [".codex/rules", ".cursor", ".cursorrules", "CURSOR.md"]
MIN_DUP_LEN = 25
FRONT_RE = re.compile(r"\A---\n.*?\n---\n", re.S)


def _norm(line):
    t = re.sub(r"^\s*(?:[-*>]|\d+\.)\s+", "", line.strip())
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) < MIN_DUP_LEN or t.startswith(("#", "|", "```", "<!--")) or set(t) <= set("-|: "):
        return None
    return t


def duplicate_rules(cfg):
    """프로젝트 규칙 · 어댑터에 같은 문장이 두 곳 이상 — 한 규칙은 가장 좁은 문서 한 곳에만 (feedback 스킬)"""
    shipped = set()  # 템플릿이 원래 넣는 문장은 제외 (오탐 방지)
    for f in list((CORE / "templates").glob("*.md")):
        shipped |= {n for n in map(_norm, f.read_text().splitlines()) if n}
    sources = [(f"{g}/{p.name}", p, g == "project") for g, p in sync.rule_sources(cfg)]
    for name in ("CLAUDE.md", "AGENTS.md"):
        if (ROOT / name).exists():
            sources.append((name, ROOT / name, True))
    seen = {}
    for label, path, owned in sources:
        text = sync.BLOCK_RE.sub("", path.read_text())
        # frontmatter(description · paths)는 문장이 아니다 — 대상 경로가 겹치는 규칙은 정상. 줄 번호는 유지한다
        text = FRONT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        for no, line in enumerate(text.splitlines(), 1):
            n = _norm(line)
            if n and n not in shipped:
                seen.setdefault(n, []).append((label, no, owned))
    out = []
    for n, locs in seen.items():
        files = {l for l, _, _ in locs}
        if len(files) > 1 and any(o for _, _, o in locs):
            out.append(f"같은 규칙이 여러 문서에 있다: \"{n[:60]}…\" — {', '.join(f'{l}:{no}' for l, no, _ in locs)} (가장 좁은 한 곳에만 둔다)")
    return out


def main():
    problems = []
    if not CONFIG_PATH.exists():
        print("하네스가 초기화되지 않았습니다: .harness/core/harness init <팩>")
        sys.exit(1)
    cfg = load_config()
    pack = cfg.get("pack")
    if pack and not (pack_dir(pack) / "pack.json").exists():
        problems.append(f"config.json 의 팩 '{pack}' 이 .harness/core/packs/ 에 없습니다")

    problems += sync.link_problems(cfg)
    for p in FORBIDDEN_COPIES:
        if (ROOT / p).exists():
            problems.append(f"규칙 사본이 있습니다: {p} — 원본은 .harness/rules/ 하나만 둔다")

    tracked = tracked_files()
    always = set(cfg.get("always_loaded_rules", []))
    rules = sync.rule_sources(cfg)
    for group, src in rules:
        fields, paths = front_matter(src.read_text())
        label = f"{group}/{src.name}"
        if not fields.get("description"):
            problems.append(f"규칙 {label}: frontmatter 에 description 이 없습니다")
        if not paths:
            if src.name not in always:
                problems.append(f"규칙 {label}: paths 가 없습니다 (항상 로드할 내용은 project.md 에 둔다)")
            continue
        if src.name in always:
            problems.append(f"규칙 {label}: 항상 로드되는 규칙에 paths 가 있습니다")
        # 프로젝트 규칙은 paths 중 하나 이상이 실제 파일에 맞아야 한다 (폴더 이름이 바뀌어 아무 데서도 로드되지 않는 규칙 감지).
        # 아직 없는 폴더(첫 기능 전의 data/ 등)를 미리 적는 것은 허용한다.
        if group == "project" and not any(glob_regex(p).match(f) for p in paths for f in tracked):
            problems.append(f"규칙 {label}: paths ({', '.join(paths)}) 에 맞는 파일이 하나도 없습니다")

    for name, src in sync.agent_sources(cfg).items():
        fields, _ = front_matter(src.read_text())
        for key in ("name", "description", "tools"):
            if key not in fields:
                problems.append(f"역할 {name}: frontmatter 에 {key} 가 없습니다")
        if fields.get("name") and fields["name"] != name:
            problems.append(f"역할 {name}: name 이 파일명과 다릅니다 ({fields['name']})")
    skills = sync.skill_sources(cfg)
    for name, src in skills.items():
        fields, _ = front_matter((src / "SKILL.md").read_text())
        for key in ("name", "description"):
            if key not in fields:
                problems.append(f"스킬 {name}: frontmatter 에 {key} 가 없습니다")
        if fields.get("name") and fields["name"] != name:
            problems.append(f"스킬 {name}: name 이 폴더명과 다릅니다 ({fields['name']})")

    if p := sync.agents_md_problem(cfg):
        problems.append(p)
    if p := sync.settings_problem():
        problems.append(p)
    problems += duplicate_rules(cfg)
    if not (ROOT / "CLAUDE.md").exists():
        problems.append("CLAUDE.md 가 없습니다 (`harness init`)")

    if CORE.parent == HARNESS and (CORE / ".git").exists():
        dirty = git("status", "--porcelain", cwd=CORE, check=False).strip()
        if dirty:
            problems.append("공유 하네스(.harness/core)가 프로젝트 안에서 수정됐습니다 — 되돌리고 템플릿 레포에서 고친다:\n"
                            + "\n".join(f"      {l}" for l in dirty.splitlines()[:10]))

    events.record("fail" if problems else "pass", check="rules", rules=["harness-sync"] * len(problems))
    if problems:
        print("하네스 구성 검사 실패 (대부분 `.harness/core/harness sync` 로 고친다):")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    print(f"하네스 구성 검사 통과: 팩 {pack or '없음'} · 규칙 {len(rules)}개 · 역할 {len(sync.agent_sources(cfg))}개 · 스킬 {len(skills)}개")


if __name__ == "__main__":
    main()
