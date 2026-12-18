"""
하네스 공통 — 경로 · 설정 · 팩 로딩.

배치: 프로젝트/.harness/core/ (= 이 템플릿 레포, git 서브모듈)
  CORE = .harness/core          공유 하네스 (프로젝트에서 고치지 않는다)
  ROOT = 프로젝트 루트          (.harness/core 의 두 단계 위)
  HARNESS = ROOT/.harness       프로젝트 소유 (config.json · rules/ · decisions/ · feedback-log.md)

템플릿 레포를 직접 시험할 때는 HARNESS_PROJECT_ROOT 로 프로젝트 루트를 지정한다.
"""
import copy
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]


def _project_root():
    env = os.environ.get("HARNESS_PROJECT_ROOT")
    if env:
        return Path(env).resolve()
    if CORE.parent.name == ".harness":
        return CORE.parent.parent
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip() or ".").resolve()


ROOT = _project_root()
HARNESS = ROOT / ".harness"
CONFIG_PATH = HARNESS / "config.json"
OUT = HARNESS / "out"
WORKSPACE = HARNESS / "_workspace"   # 역할 산출물 · 작업 상태 (gitignore, 작업이 끝나면 자동 정리)
# 하네스가 쓰는 로컬 파일 — 상태 비교 · 해시에서 뺀다
LOCAL_DIRS = (".harness/out/", ".harness/_workspace/")


def is_local(path):
    """하네스 로컬 파일 · 파이썬 캐시 — 상태 비교 · 해시 · 변경 목록에서 뺀다"""
    return path.startswith(LOCAL_DIRS) or path.startswith(".harness/core") or "__pycache__/" in path or path.endswith(".pyc")

# 강제 push 차단 규칙. `git.force_push: "ask"` 일 때 pre_tool 훅이 이 규칙만 --force-with-lease 경우에 건너뛴다.
FORCE_PUSH_PATTERN = r"\bgit\s+push\b[^;&|]*(\s--force\b|\s--force-with-lease\b|\s-[a-zA-Z]*f\b|\s\+\S)"
FORCE_PUSH_REASON = "강제 push 금지"

# 모든 팩 · 프로젝트에 공통인 기본값. 팩(pack.json) → 프로젝트(config.json) 순서로 덮어쓴다.
# 리스트는 이어 붙이고(중복 제거), 값은 덮어쓴다.
DEFAULTS = {
    "pack": None,
    "design_done": False,
    "base_branch": "main",
    "protected_branches": ["main"],
    "branch_prefixes": ["feat", "fix", "refactor", "chore", "docs", "test", "style", "ci", "hotfix"],
    "commit_types": ["feat", "fix", "refactor", "chore", "docs", "test", "style", "ci", "build", "perf", "revert"],
    "always_loaded_rules": ["core.md", "project.md"],
    "source_dirs": [],
    "test_dirs": [],
    "risk_areas": [],
    "commands": {},
    "layers": [],
    # TDD Guard (scripts/tdd.py) — 기본 꺼짐. project-design 이 테스트 정책에 따라 켜고 대상 경로를 채운다
    "tdd": {"enabled": False, "paths": [], "exclude": []},
    # Mutation Guard (scripts/guard.py) — planner · reviewer 서브에이전트의 허용 범위 밖 변경 검출 · 차단. 기본 켬
    "guard": {"enabled": True},
    # 요구사항 추적 (scripts/traceability.py) — 기본 꺼짐. REQ → 시나리오 → 테스트 연결을 문서 · 코드에서 검사
    "trace": {"enabled": False},
    # 강제 push — 기본 "deny". "ask" 면 `--force-with-lease` + 보호 브랜치가 아닌 브랜치를 적은 push 만 사용자에게 묻는다
    # (rebase 한 PR 브랜치 갱신용). --force · -f · +ref · 브랜치 생략은 "ask" 여도 막는다 (scripts/hooks/pre_tool.py)
    "git": {"force_push": "deny"},
    "secret_files": [
        r"\.(p8|p12|pem|key|cer|mobileprovision|jks|keystore)$",
        r"(^|/)\.env(?![\w.-]*\.(example|sample|template)$)(\.[\w.-]+)?$",
    ],
    "secret_value_allow": [],
    "protected": {
        "bash_deny": [
            [r"\bgit\s+reset\b[^;&|]*--hard\b", "git reset --hard 는 커밋 안 된 작업을 지운다"],
            [r"\bgit\s+clean\b[^;&|]*\s-[a-zA-Z]*f", "git clean -f 는 추적 안 된 파일을 지운다"],
            [FORCE_PUSH_PATTERN, FORCE_PUSH_REASON],
            [r"\bgit\s+push\b[^;&|]*(\s--delete\b|\s-d\b|\s:\S)", "원격 브랜치 삭제 금지"],
            [r"\bgh\s+pr\s+merge\b", "머지는 사용자가 한다"],
            [r"\bgh\s+workflow\s+run\b", "워크플로 수동 실행(배포)은 사용자가 한다"],
            [r"\bgh\s+release\s+(create|delete|edit|upload)\b", "릴리스 · 태그는 사용자가 만든다"],
            [r"\bgh\s+secret\b", "GitHub Secret 은 건드리지 않는다"],
            [r"(^|[;&|(]\s*|\bexec\s+)fastlane(\s|$)", "fastlane(배포 · 서명)은 CD 와 사용자만 실행한다"],
        ],
        "bash_ask": [
            [r"\bgit\s+push\b", "push 는 사용자 승인 후에만"],
            [r"\bgh\s+pr\s+(create|edit|close|ready)\b", "PR 생성 · 변경은 사용자 승인 후에만"],
            [r"\bgh\s+api\b[^;&|]*(-X|--method)\s*(POST|PUT|PATCH|DELETE)\b", "GitHub 설정 · 데이터 변경은 사용자 승인 후에만"],
            [r"\bgit\s+submodule\s+update\b[^;&|]*--remote", "하네스 업데이트는 사용자 승인 후에만"],
            [r"\b(harness|tdd\.py)\b[^;&|]*\btdd\s+skip\b|\btdd\.py\s+skip\b", "TDD 예외는 사용자 승인 후에만"],
        ],
        "file_deny": [
            [r"(^|/)\.harness/core/", "공유 하네스(서브모듈)는 프로젝트에서 고치지 않는다 — 템플릿 레포에서 고친다"],
            [r"(^|/)\.env(?![\w.-]*\.(example|sample|template)$)(\.[\w.-]+)?$", "환경변수 · 비밀 설정은 고치지 않는다 (.env.example 같은 예시 파일은 된다)"],
            [r"\.(p8|p12|pem|cer|mobileprovision|jks|keystore)$", "인증서 · 키 파일은 다루지 않는다"],
            [r"(^|/)\.git/", ".git 내부는 직접 고치지 않는다"],
        ],
        "file_ask": [
            [r"(^|/)\.github/", "CI/CD 설정 변경은 사용자 확인 필요"],
            [r"(^|/)\.claude/settings[^/]*\.json$", "훅 · 권한 설정 변경은 사용자 확인 필요 (하네스 우회 방지)"],
            [r"(^|/)\.harness/config\.json$", "하네스 설정 변경은 사용자 확인 필요 (하네스 우회 방지)"],
            [r"(^|/)\.harness/checks\.py$", "프로젝트 검사 변경은 사용자 확인 필요 (하네스 우회 방지)"],
            [r"(^|/)\.harness/tdd-skip\.json$", "TDD 예외 변경은 사용자 확인 필요 (하네스 우회 방지)"],
            [r"(^|/)fastlane/", "배포 설정 변경은 사용자 확인 필요"],
        ],
    },
}


def merge(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = merge(base[k], v) if k in base else v
        return out
    if isinstance(base, list) and isinstance(over, list):
        out = list(base)
        for v in over:
            if v not in out:
                out.append(v)
        return out
    return over


def read_project_config():
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text())


def pack_dir(name):
    return CORE / "packs" / name if name else None


def load_config():
    project = read_project_config()
    cfg = copy.deepcopy(DEFAULTS)
    name = project.get("pack")
    if name and (pack_dir(name) / "pack.json").exists():
        cfg = merge(cfg, json.loads((pack_dir(name) / "pack.json").read_text()))
    return merge(cfg, project)


def _load_module(path, name):
    if not path or not path.exists():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    import sys
    prev, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # 프로젝트 폴더에 __pycache__ 를 만들지 않는다
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = prev
    return module


def load_checks(cfg):
    """[팩 검사 모듈, 프로젝트 검사 모듈(.harness/checks.py)] — 없는 것은 빠진다."""
    mods = [
        _load_module(pack_dir(cfg.get("pack")) / "checks.py" if cfg.get("pack") else None, "pack_checks"),
        _load_module(HARNESS / "checks.py", "project_checks"),
    ]
    return [m for m in mods if m]


# 레포를 고정하는 git 환경 변수 (`git rev-parse --local-env-vars`). git 훅 안에서는 git 이 GIT_DIR 등을 넣어 주는데,
# worktree 에서는 절대 경로라 다른 레포(.harness/core 서브모듈)를 부를 때 그대로 넘기면 바깥 레포를 보게 된다.
GIT_REPO_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_NO_REPLACE_OBJECTS",
                "GIT_REPLACE_REF_BASE", "GIT_PREFIX", "GIT_SHALLOW_FILE", "GIT_CONFIG", "GIT_IMPLICIT_WORK_TREE",
                "GIT_INTERNAL_SUPER_PREFIX")


def git(*args, cwd=None, check=True):
    env = None
    if cwd is not None and Path(cwd).resolve() != ROOT.resolve():
        env = {k: v for k, v in os.environ.items() if k not in GIT_REPO_ENV}
    return subprocess.run(["git", "-C", str(cwd or ROOT), *args], capture_output=True, text=True, check=check,
                          env=env).stdout


def tracked_files():
    """커밋된 파일 + 아직 add 하지 않은 새 파일 (gitignore 제외)"""
    return [f for f in git("ls-files", "--cached", "--others", "--exclude-standard", check=False).split("\n") if f]


def glob_regex(pattern):
    """paths frontmatter 의 glob(**, *, ?) → 정규식"""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + "$")


def front_matter(text):
    """--- 블록 → ({키: 값}, [paths])"""
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, []
    body = m.group(1)
    fields = dict(re.findall(r"^(\w+):[ \t]*(\S.*)$", body, re.M))
    paths = []
    pm = re.search(r"^paths:\s*\n((?:\s*-\s*.+\n?)+)", body, re.M)
    if pm:
        paths = re.findall(r'^\s*-\s*"?([^"\n]+?)"?\s*$', pm.group(1), re.M)
    return fields, paths


def has_head(cwd=None):
    return subprocess.run(["git", "-C", str(cwd or ROOT), "rev-parse", "-q", "--verify", "HEAD"], capture_output=True).returncode == 0


def base_ref(cfg):
    branch = cfg.get("base_branch", "main")
    for ref in (f"origin/{branch}", branch):
        if subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", ref], capture_output=True).returncode == 0:
            return ref
    return "HEAD" if has_head() else None


def changed_files(cfg):
    """기준 브랜치 이후 바뀐 파일 (커밋 · 커밋 안 됨 · 새 파일, 삭제 포함, 하네스 로컬 파일 제외)"""
    base = base_ref(cfg)
    files = set()
    if base:
        mb = git("merge-base", base, "HEAD", check=False).strip() or base
        files |= set(git("diff", "--name-only", mb, check=False).split("\n"))
    else:
        files |= set(git("ls-files", "--cached", check=False).split("\n"))
    files |= set(git("ls-files", "--others", "--exclude-standard", check=False).split("\n"))
    return sorted(f for f in files if f and not is_local(f))


def file_states(cwd=None):
    """{경로: 내용 해시 | "deleted"} — HEAD 와 다른 추적 파일 + 추적 안 된 파일(무시 제외). 하네스 로컬 파일 · 서브모듈 제외."""
    import hashlib
    root = Path(cwd or ROOT)
    paths = set()
    if has_head(root):
        paths |= set(git("diff", "--name-only", "HEAD", cwd=root, check=False).split("\n"))
    else:
        paths |= set(git("ls-files", "--cached", cwd=root, check=False).split("\n"))
    paths |= set(git("ls-files", "--others", "--exclude-standard", cwd=root, check=False).split("\n"))
    out = {}
    for p in sorted(x for x in paths if x and not is_local(x)):
        f = root / p
        if f.is_symlink():
            out[p] = "link:" + os.readlink(f)
        elif f.is_file():
            out[p] = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
        elif not f.exists():
            out[p] = "deleted"
    return out


def tree_entries(cwd=None):
    """작업 트리 전체 내용 = {경로: blob 해시} (커밋 여부와 무관, gitignore 존중, 하네스 로컬 파일 제외)"""
    import tempfile
    root = Path(cwd or ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, "index")}
        run = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, env=env)
        if has_head(root):
            run("read-tree", "HEAD")
        run("add", "-A")
        tree = run("write-tree").stdout.strip()
        listing = run("ls-tree", "-r", tree).stdout if tree else ""
    out = {}
    for line in listing.splitlines():
        meta, path = line.split("\t", 1)
        cache = "__pycache__/" in path or path.endswith(".pyc")
        if not cache and (not is_local(path) or path.startswith(".harness/core")):  # 하네스 포인터는 상태에 포함
            out[path] = meta.split()[2]
    return out


def fingerprint(entries, include=None):
    """tree_entries 를 한 해시로. include(path) 가 참인 경로만."""
    import hashlib
    h = hashlib.sha256()
    for p, v in sorted(entries.items()):
        if include is None or include(p):
            h.update(f"{p}\0{v}\n".encode())
    return h.hexdigest()[:16]
