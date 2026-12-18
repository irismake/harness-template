"""
Node 팩 회귀 테스트 — npm 패키지 설치 없이 돈다 (node 가 있으면 node:test 실행까지 확인한다).

실행: python3 -m unittest discover -s tests -v
"""
import importlib.util
import json
import shutil
import sys
import unittest
from pathlib import Path

from test_harness import TEMPLATE, Project

PACK = TEMPLATE / "packs/node"


def load(path, name):
    sys.path.insert(0, str(TEMPLATE / "scripts"))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


checks = load(PACK / "checks.py", "node_checks_under_test")


def node_project(p, deps=None, dev=None):
    p.write("package.json", json.dumps({"name": "demo", "private": True,
                                        "dependencies": deps or {}, "devDependencies": dev or {}}))
    p.write("src/index.ts", "export const ok = true\n")


class NodeInitTest(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        node_project(self.p)
        (self.p.root / "test").mkdir()
        self.p.harness("init", "node")

    def tearDown(self):
        self.p.tmp.cleanup()

    def test_init_detects_dirs_and_links_pack(self):
        r = self.p.root
        cfg = json.loads((r / ".harness/config.json").read_text())
        self.assertEqual(cfg["pack"], "node")
        self.assertEqual(cfg["source_dirs"], ["src/"])
        self.assertEqual(cfg["test_dirs"], ["test/"])
        for link in [".claude/rules/node/typescript.md", ".claude/rules/node/testing.md", ".claude/rules/node/platform.md",
                     ".claude/skills/project-design"]:
            self.assertTrue((r / link).is_symlink() and (r / link).exists(), link)
        gi = (r / ".gitignore").read_text()
        self.assertIn("node_modules/", gi)
        self.assertIn("!.env.example", gi)
        self.assertIn("name: Node", (r / ".github/workflows/ci.yml").read_text())
        self.assertIn("Node · TypeScript", (r / ".claude/skills/project-design/SKILL.md").read_text())
        self.assertIn("통과", self.p.harness("check-rules").stdout)

    def test_existing_ci_is_kept(self):
        p = Project()
        try:
            node_project(p)
            p.write(".github/workflows/ci.yml", "name: Mine\n")
            p.harness("init", "node")
            self.assertEqual((p.root / ".github/workflows/ci.yml").read_text(), "name: Mine\n")
        finally:
            p.tmp.cleanup()


class NodeCheckCodeTest(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        node_project(self.p)
        self.p.harness("init", "node")
        self.assertEqual(self.p.commit("chore: 하네스 설치", verify=False).returncode, 0)

    def tearDown(self):
        self.p.tmp.cleanup()

    def out(self):
        return self.p.harness("check-code", check=False).stdout

    def test_clean_code_passes(self):
        self.p.write("src/greet.ts", "export function greet(name: string): string {\n  return `Hello, ${name}`\n}\n")
        r = self.p.harness("check-code", check=False)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_logging_and_sensitive_log(self):
        self.p.write("src/auth.ts",
                     "export function f(accessToken: string, req: any) {\n"
                     "  console.log('x')\n"                                   # 2 logging
                     "  console.error('토큰 갱신 실패', err)\n"                # 3 문자열 속 단어는 괜찮다
                     "  console.warn(`token=${accessToken}`)\n"               # 4 sensitive
                     "  logger.info({ userId, hasToken: !!accessToken })\n"   # 5 상태만
                     "  logger.debug('auth', accessToken)\n"                  # 6 sensitive
                     "  console.error(req.headers)\n"                         # 7 sensitive (Authorization)
                     "  // console.log('주석은 괜찮다')\n"                     # 8
                     "  logger.info(`len=${accessToken.length}`)\n"           # 9 길이만
                     "  myconsole.log('x')\n"                                 # 10 다른 객체
                     "  console.error('fcm token delete error:', tokensError)\n"  # 11 오류 객체
                     "}\n")
        out = self.out()
        self.assertIn("[logging] src/auth.ts:2", out)
        self.assertNotIn("auth.ts:3", out)
        self.assertIn("[sensitive-log] src/auth.ts:4", out)
        self.assertNotIn("auth.ts:5", out)
        self.assertIn("[sensitive-log] src/auth.ts:6", out)
        self.assertIn("[sensitive-log] src/auth.ts:7", out)
        self.assertNotIn("auth.ts:8", out)
        self.assertNotIn("auth.ts:9", out)
        self.assertNotIn("auth.ts:10", out)
        self.assertNotIn("auth.ts:11", out)

    def test_console_allowed_in_tests_outside_sources_and_by_config(self):
        self.p.write("src/a.test.ts", "test('a', () => { console.log('x') })\n")
        self.p.write("scripts/once.ts", "console.log('x')\n")
        self.p.write("src/types.d.ts", "declare const x: string\nconsole.log(x)\n")
        self.assertNotIn("[logging]", self.out())
        self.p.write("src/b.ts", "console.log('x')\n")
        self.assertIn("[logging] src/b.ts:1", self.out())
        cfg_path = self.p.root / ".harness/config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["node"] = {"console": "allow"}
        cfg_path.write_text(json.dumps(cfg))
        self.assertNotIn("[logging]", self.out())

    def test_secret_files(self):
        self.p.write(".env", "A=1\n")
        self.p.write(".env.production", "A=1\n")
        self.p.write(".npmrc", "//registry.npmjs.org/:_authToken=x\n")
        self.p.write("firebase-adminsdk-abc.json", "{}\n")
        self.p.run("git", "add", "-f", ".env", ".env.production", ".npmrc", "firebase-adminsdk-abc.json")
        out = self.p.harness("check-code", "--staged", check=False).stdout
        for f in (".env", ".env.production", ".npmrc", "firebase-adminsdk-abc.json"):
            self.assertIn(f"[secret-file] {f}", out)
        self.p.write(".env.example", "A=\n")
        self.p.write("web/.env.local.example", "A=\n")
        self.p.run("git", "add", "-f", ".env.example", "web/.env.local.example")
        out = self.p.harness("check-code", "--staged", check=False).stdout
        self.assertNotIn(".env.example", out)
        self.assertNotIn(".env.local.example", out)

    def test_layers_with_ts_imports(self):
        cfg_path = self.p.root / ".harness/config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["layers"] = [{"files": "src/modules/**/*.service.ts", "forbid": ["express"], "message": "service 는 HTTP 를 모른다"}]
        cfg_path.write_text(json.dumps(cfg))
        self.p.write("src/modules/user/user.service.ts", "import type { Request } from 'express'\n")
        self.p.write("src/modules/user/user.routes.ts", "import { Router } from 'express'\n")
        out = self.out()
        self.assertIn("[layer] src/modules/user/user.service.ts:1", out)
        self.assertNotIn("user.routes.ts", out)

    def test_post_edit_hook_checks_ts(self):
        self.p.write("src/a.ts", "console.log('x')\n")
        r = self.p.hook("post_edit", {"tool_input": {"file_path": str(self.p.root / "src/a.ts")}})
        self.assertEqual(r.returncode, 2)
        self.assertIn("[logging]", r.stderr)
        self.p.write("src/b.md", "console.log('x')\n")
        r = self.p.hook("post_edit", {"tool_input": {"file_path": str(self.p.root / "src/b.md")}})
        self.assertEqual(r.returncode, 0)


class NodeProtectedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project()
        node_project(cls.p)
        cls.p.harness("init", "node")

    @classmethod
    def tearDownClass(cls):
        cls.p.tmp.cleanup()

    def bash(self, command):
        return self.p.decision({"tool_name": "Bash", "tool_input": {"command": command}})

    def edit(self, rel):
        return self.p.decision({"tool_name": "Edit", "tool_input": {"file_path": str(self.p.root / rel)}})

    def test_bash(self):
        self.assertEqual(self.bash("npm install zod"), "ask")
        self.assertEqual(self.bash("npm i -D vitest"), "ask")
        self.assertEqual(self.bash("pnpm add hono"), "ask")
        self.assertEqual(self.bash("npm uninstall sharp"), "ask")
        self.assertEqual(self.bash("npm install"), "allow")
        self.assertEqual(self.bash("npm install && npm test"), "allow")
        self.assertEqual(self.bash("npm ci"), "allow")
        self.assertEqual(self.bash("npm run build"), "allow")
        self.assertEqual(self.bash("npx tsc --noEmit"), "allow")
        self.assertEqual(self.bash("grep -rn 'npm publish' docs"), "allow")
        self.assertEqual(self.bash("echo \"railway up\" | cat"), "allow")
        self.assertEqual(self.bash("cd web && npm publish"), "deny")
        self.assertEqual(self.bash("npx vercel --prod"), "deny")
        self.assertEqual(self.bash("npm publish"), "deny")
        self.assertEqual(self.bash("railway up"), "deny")
        self.assertEqual(self.bash("railway variables set A=1"), "deny")
        self.assertEqual(self.bash("npx supabase db push"), "ask")

    def test_files(self):
        self.assertEqual(self.edit(".env"), "deny")
        self.assertEqual(self.edit(".env.local"), "deny")
        self.assertEqual(self.edit(".env.example"), "allow")
        self.assertEqual(self.edit("web/.env.local.example"), "allow")
        self.assertEqual(self.edit(".npmrc"), "deny")
        self.assertEqual(self.edit("package.json"), "ask")
        self.assertEqual(self.edit("package-lock.json"), "ask")
        self.assertEqual(self.edit("tsconfig.json"), "ask")
        self.assertEqual(self.edit("eslint.config.mjs"), "ask")
        self.assertEqual(self.edit("Dockerfile"), "ask")
        self.assertEqual(self.edit("src/index.ts"), "allow")


class NodeTddHelpersTest(unittest.TestCase):
    def test_is_test_and_has_tests(self):
        for path in ["src/a.test.ts", "src/a.spec.tsx", "src/__tests__/a.ts", "test/a.ts", "tests/helpers/db.ts"]:
            self.assertTrue(checks.is_test(path), path)
        for path in ["src/a.ts", "src/testing.ts", "test/README.md", "src/latest.ts"]:
            self.assertFalse(checks.is_test(path), path)
        self.assertTrue(checks.has_tests("describe('a', () => {})"))
        self.assertTrue(checks.has_tests("test.each([1])('x', () => {})"))
        self.assertFalse(checks.has_tests("export const fixture = { id: 1 }"))
        self.assertFalse(checks.has_tests("const result = latest(1)"))

    def test_test_for_and_import_keys(self):
        self.assertEqual(checks.test_for("src/lib/auth.ts"), "src/lib/auth.test.ts")
        self.assertIsNone(checks.test_for("src/lib/auth.test.ts"))
        self.assertIsNone(checks.test_for("src/types.d.ts"))
        keys = checks.import_keys(Path("."), "src/lib/auth.ts")
        hit = lambda line: any(k in line for k in keys)  # noqa: E731
        self.assertTrue(hit("import { sign } from '@/lib/auth'"))
        self.assertTrue(hit('import { sign } from "../../src/lib/auth.js"'))
        self.assertFalse(hit("import { x } from '@/lib/authStore'"))
        self.assertTrue(any(k in "import x from '@/lib/jwt'" for k in checks.import_keys(Path("."), "src/lib/jwt/index.ts")))

    def test_parse_json_report(self):
        root = Path("/repo")
        data = {"testResults": [
            {"name": "/repo/src/a.test.ts", "status": "passed", "assertionResults": [{"status": "passed", "title": "a"}]},
            {"name": "/repo/src/b.test.ts", "status": "failed",
             "assertionResults": [{"status": "passed"}, {"status": "failed", "fullName": "b fails", "failureMessages": ["Expected 1"]}]},
            {"name": "/repo/src/c.test.ts", "status": "failed", "message": "Cannot find module './c'", "assertionResults": []},
        ]}
        self.assertEqual(checks.parse_json_report(root, data),
                         {"src/a.test.ts": "pass", "src/b.test.ts": "fail", "src/c.test.ts": "load_error"})

    def test_command_vars(self):
        p = Project()
        try:
            node_project(p, dev={"vitest": "^3"})
            self.assertEqual(checks.command_vars(p.root), {"pm": "npm", "npx": "npx", "test": "npx vitest run"})
            p.write("pnpm-lock.yaml", "")
            node_project(p, dev={"jest": "^30"})
            self.assertEqual(checks.command_vars(p.root)["test"], "pnpm exec jest")
            node_project(p, dev={"tsx": "^4"})
            self.assertEqual(checks.command_vars(p.root)["test"], "node --import tsx --test")
        finally:
            p.tmp.cleanup()


@unittest.skipUnless(shutil.which("node"), "node 가 없다")
class NodeRunTestsTest(unittest.TestCase):
    """node:test 실행기 — harness test 가 파일별 결과를 남기는지 (패키지 설치 없이)"""

    def setUp(self):
        self.p = Project()
        node_project(self.p)
        self.p.harness("init", "node")
        self.p.write("test/pass.test.mjs", "import test from 'node:test'\ntest('ok', () => {})\n")
        self.p.write("test/fail.test.mjs", "import test from 'node:test'\nimport assert from 'node:assert'\n"
                                           "test('no', () => assert.equal(1, 2))\n")
        self.p.write("test/helpers/fixture.mjs", "export const x = 1\n")

    def tearDown(self):
        self.p.tmp.cleanup()

    def test_harness_test_reports_per_file(self):
        r = self.p.harness("test", "test/pass.test.mjs", check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.p.harness("test", "test/", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn("test/pass.test.mjs: pass", r.stdout)
        self.assertIn("test/fail.test.mjs: fail", r.stdout)
        self.assertNotIn("fixture.mjs", r.stdout, "describe · test 가 없는 헬퍼는 실행하지 않는다")


if __name__ == "__main__":
    unittest.main()
