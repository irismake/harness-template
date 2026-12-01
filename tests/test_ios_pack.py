"""
iOS 팩 회귀 테스트 — Xcode 없이 돈다 (xcodebuild · swiftformat · swiftlint 가 필요한 부분은 tests/ios_fixture.sh).

실행: python3 -m unittest discover -s tests -v
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from test_harness import TEMPLATE, Project

PACK = TEMPLATE / "packs/ios"


def load(path, name):
    sys.path.insert(0, str(TEMPLATE / "scripts"))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


checks = load(PACK / "checks.py", "ios_checks_under_test")
xctest = load(PACK / "tools/xctest.py", "ios_xctest_under_test")


def make_classic_tests(p, name="Demo"):
    """new_app 골격의 테스트 타깃만 예전 방식(PBXGroup — 파일마다 등록)으로 바꾼다."""
    pbx = p.root / f"{name}.xcodeproj/project.pbxproj"
    text = pbx.read_text().replace(
        f"isa = PBXFileSystemSynchronizedRootGroup;\n\t\t\tpath = {name}Tests;",
        f"isa = PBXGroup;\n\t\t\tchildren = (\n\t\t\t);\n\t\t\tpath = {name}Tests;")
    pbx.write_text(text)
    return pbx


def new_app(p, name="Demo", *extra):
    return p.run(sys.executable, ".harness/core/packs/ios/tools/new_app.py", "--name", name, "--org", "com.example", *extra)


class IosInitTest(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        new_app(self.p)
        self.p.harness("init", "ios")

    def tearDown(self):
        self.p.tmp.cleanup()

    def test_init_detects_app_and_test_dirs(self):
        cfg = json.loads((self.p.root / ".harness/config.json").read_text())
        self.assertEqual(cfg["pack"], "ios")
        self.assertEqual(cfg["source_dirs"], ["Demo/"])
        self.assertEqual(cfg["test_dirs"], ["DemoTests/"])

    def test_init_links_pack_rules_and_skill(self):
        r = self.p.root
        for link in [".claude/rules/ios/swift.md", ".claude/rules/ios/platform.md", ".claude/rules/ios/testing.md",
                     ".claude/skills/project-design"]:
            self.assertTrue((r / link).is_symlink() and (r / link).exists(), link)
        self.assertIn("xcuserdata/", (r / ".gitignore").read_text())
        self.assertIn("name: iOS", (r / ".github/workflows/ci.yml").read_text())
        self.assertIn("iOS", (r / ".claude/skills/project-design/SKILL.md").read_text())
        self.assertIn("통과", self.p.harness("check-rules").stdout)

    def test_init_without_project_leaves_dirs_empty(self):
        p = Project()
        try:
            p.harness("init", "ios")
            cfg = json.loads((p.root / ".harness/config.json").read_text())
            self.assertNotIn("source_dirs", cfg)
        finally:
            p.tmp.cleanup()


class IosCheckCodeTest(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        new_app(self.p)
        self.p.harness("init", "ios")
        self.assertEqual(self.p.commit("chore: 하네스 설치", verify=False).returncode, 0)

    def tearDown(self):
        self.p.tmp.cleanup()

    def out(self):
        return self.p.harness("check-code", check=False).stdout

    def test_generated_skeleton_is_clean(self):
        self.p.write("Demo/Greeting.swift", "func greeting(_ name: String) -> String {\n  \"Hello, \\(name)\"\n}\n")
        self.assertEqual(self.p.harness("check-code", check=False).returncode, 0, self.out())

    def test_logging_and_sensitive_log(self):
        self.p.write("Demo/Leak.swift",
                     'import OSLog\nlet logger = Logger()\n'
                     'func f(accessToken: String) {\n'
                     '  print("x")\n'
                     '  logger.debug("token=\\(accessToken)")\n'
                     '  logger.debug("token=\\(accessToken, privacy: .private)")\n'
                     '  logger.info("token 있음: \\(accessToken.isEmpty == false)")\n'
                     '  NSLog("y")\n'
                     '  // print("주석은 괜찮다")\n'
                     '}\n'
                     'struct Printer {\n  func print(_ text: String) {}\n  func dump() {}\n}\n')
        out = self.out()
        self.assertIn("[logging] Demo/Leak.swift:4", out)
        self.assertIn("[sensitive-log] Demo/Leak.swift:5", out)
        self.assertNotIn("Leak.swift:6", out)
        self.assertNotIn("Leak.swift:7", out)
        self.assertIn("[logging] Demo/Leak.swift:8", out)
        self.assertNotIn("Leak.swift:9", out)
        self.assertNotIn("Leak.swift:12", out, "func print( 선언은 호출이 아니다")
        self.assertNotIn("Leak.swift:13", out)

    def test_swift_directive_lines_are_not_comments(self):
        # `#Preview` · `#if` 는 Swift 코드다 — 한 줄짜리 #Preview 안의 print 도 잡는다
        self.p.write("Demo/Row.swift",
                     'import SwiftUI\nstruct Row: View {\n  var body: some View { Text("a") }\n}\n'
                     '#Preview { Row().onAppear { print("x") } }\n'
                     '# print("y") 는 Swift 가 아니지만 # 주석 취급은 유지\n')
        out = self.out()
        self.assertIn("[logging] Demo/Row.swift:5", out)
        self.assertNotIn("Row.swift:6", out)

    def test_print_in_tests_is_allowed(self):
        self.p.write("DemoTests/DebugTests.swift", 'import Testing\n@Suite struct DebugTests {\n  @Test func a() { print("x") }\n}\n')
        self.assertNotIn("[logging]", self.out())

    def test_secret_files(self):
        self.p.write("Config/Secrets.xcconfig", "API_KEY = x\n")
        self.p.write("Config/Secrets.Debug.xcconfig", "API_KEY = x\n")
        self.p.write("Config/Secrets.example.xcconfig", "API_KEY = \n")
        self.p.write("Demo/GoogleService-Info.plist", "<string>AIza" + "A" * 35 + "</string>\n")
        self.assertIn("Secrets*.xcconfig", (self.p.root / ".gitignore").read_text())
        self.p.run("git", "add", "-f", "Config", "Demo")  # .gitignore 를 우회해 강제로 넣은 경우
        out = self.p.harness("check-code", "--staged", check=False).stdout
        self.assertIn("[secret-file] Config/Secrets.xcconfig", out)
        self.assertIn("[secret-file] Config/Secrets.Debug.xcconfig", out)
        self.assertNotIn("Secrets.example.xcconfig", out)
        self.assertNotIn("GoogleService-Info", out)

    def test_synchronized_test_target_needs_no_registration(self):
        self.p.write("DemoTests/NewTests.swift", "import Testing\n@Suite struct NewTests {}\n")
        self.assertNotIn("[test-registration]", self.out())

    def test_unregistered_test_file_in_classic_target(self):
        pbx = make_classic_tests(self.p)
        pbx.write_text(pbx.read_text() + "\n/* OldTests.swift in Sources */\n")
        self.p.commit("chore: classic", verify=False)
        self.p.write("DemoTests/NewTests.swift", "import XCTest\nfinal class NewTests: XCTestCase {}\n")
        self.p.write("DemoTests/OldTests.swift", "import XCTest\nfinal class OldTests: XCTestCase {}\n")
        out = self.out()
        self.assertIn("[test-registration] DemoTests/NewTests.swift", out)
        self.assertIn("add_test_file.py DemoTests/NewTests.swift", out)
        self.assertNotIn("OldTests.swift", out)

    def test_config_literal_opt_in(self):
        code = "import Foundation\nfunc f() async throws {\n  try await Task.sleep(for: .seconds(5))\n  var r = URLRequest(url: URL(fileURLWithPath: \"/\"))\n  r.timeoutInterval = 30\n}\n" \
               "enum NetworkConstants {\n  static let timeout: TimeInterval = 30\n}\n" \
               "let defaultDelay: Duration = .seconds(1)\n" \
               "func g() async throws {\n  let r = try await fetch(timeout: 5)\n}\n"
        self.p.write("Demo/Net.swift", code)
        self.p.write("DemoTests/NetTests.swift",
                     "import Testing\n@testable import Demo\n@Suite struct NetTests {\n"
                     "  @Test func a() { #expect(client.timeout == 30) }\n"
                     "  @Test func b() { #expect(client.timeout == NetworkConstants.timeout) }\n"
                     "  @Test func c() { #expect(parse(\"3\") == 3) }\n}\n")
        self.assertNotIn("[config-literal]", self.out())
        cfg_path = self.p.root / ".harness/config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["config_literals"] = {"enabled": True}
        cfg_path.write_text(json.dumps(cfg))
        out = self.out()
        self.assertIn("[config-literal] Demo/Net.swift:3", out)
        self.assertIn("[config-literal] Demo/Net.swift:5", out)
        self.assertNotIn("Net.swift:8", out)
        self.assertNotIn("Net.swift:10", out, "파일 최상위 let 은 상수 선언")
        self.assertIn("[config-literal] Demo/Net.swift:12", out)  # 함수 안 지역 let 은 상수 한 곳이 아니다
        self.assertIn("[config-literal] DemoTests/NetTests.swift:4", out)
        self.assertNotIn("NetTests.swift:5", out)
        self.assertNotIn("NetTests.swift:6", out)

    def test_layers_with_swift_imports(self):
        cfg_path = self.p.root / ".harness/config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["layers"] = [{"files": "Demo/Domain/**", "forbid": ["SwiftUI", "UIKit"], "message": "Domain 은 UI 프레임워크를 모른다"}]
        cfg_path.write_text(json.dumps(cfg))
        self.p.write("Demo/Domain/User.swift", "import SwiftUI\nstruct User {}\n")
        self.p.write("Demo/Presentation/UserView.swift", "import SwiftUI\n")
        out = self.out()
        self.assertIn("[layer] Demo/Domain/User.swift:1", out)
        self.assertNotIn("UserView.swift", out)

    def test_post_edit_hook_checks_swift(self):
        self.p.write("Demo/A.swift", 'func f() { print("x") }\n')
        r = self.p.hook("post_edit", {"tool_input": {"file_path": str(self.p.root / "Demo/A.swift")}})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("[logging]", r.stderr)


class IosPreToolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Project()
        cls.p.harness("init", "ios")

    @classmethod
    def tearDownClass(cls):
        cls.p.tmp.cleanup()

    def test_bash(self):
        cases = {
            "xcrun altool --upload-app -f a.ipa": "deny",
            "xcrun notarytool submit a.zip": "deny",
            "security import cert.p12 -k login.keychain": "deny",
            "fastlane ios beta": "deny",
            "xcodebuild archive -scheme Demo": "ask",
            "xcodebuild -exportArchive -archivePath a": "ask",
            "swift package update": "ask",
            "pod install": "ask",
            "agvtool new-marketing-version 2.0": "ask",
            "xcodebuild test -scheme Demo -destination 'platform=iOS Simulator,name=iPhone 16'": "allow",
            "xcodebuild -list": "allow",
            "swiftformat Demo --lint": "allow",
            "security add-trusted-cert -d cert.cer": "deny",
            "security create-keychain -p x build.keychain": "deny",
            "security default-keychain -s build.keychain": "deny",
            "security find-identity -v": "allow",
            "security find-certificate -a": "allow",
            "grep -r archive docs": "allow",
        }
        for command, expected in cases.items():
            self.assertEqual(self.p.decision({"tool_name": "Bash", "tool_input": {"command": command}}), expected, command)

    def test_files(self):
        cases = {
            "Config/Secrets.xcconfig": "deny",
            "Config/Secrets.Release.xcconfig": "deny",
            "AuthKey_ABC123.p8": "deny",
            "dist/cert.p12": "deny",
            "Config/Secrets.example.xcconfig": "ask",
            "Demo.xcodeproj/project.pbxproj": "ask",
            "Demo.xcodeproj/xcshareddata/xcschemes/Demo.xcscheme": "ask",
            "Package.resolved": "ask",
            "Demo/Info.plist": "ask",
            "Demo/Demo.entitlements": "ask",
            ".swiftlint.yml": "ask",
            ".swiftformat": "ask",
            "Demo/ContentView.swift": "allow",
            "DemoTests/DemoTests.swift": "allow",
        }
        for rel, expected in cases.items():
            self.assertEqual(self.p.decision({"tool_name": "Edit", "tool_input": {"file_path": str(self.p.root / rel)}}),
                             expected, rel)


class IosTddLinkTest(unittest.TestCase):
    def test_is_test(self):
        for path, expected in {"DemoTests/AFooTests.swift": True, "DemoTests/Helpers/Stub.swift": True,
                               "DemoUITests/LoginUITests.swift": True, "Tests/CoreTests/ATests.swift": True,
                               "Demo/Foo.swift": False, "Demo/Tests.md": False}.items():
            self.assertEqual(checks.is_test(path), expected, path)

    def test_test_for(self):
        self.assertEqual(checks.test_for("Demo/Network/APIClient.swift"), "DemoTests/Network/APIClientTests.swift")
        self.assertIsNone(checks.test_for("DemoTests/ATests.swift"))
        self.assertIsNone(checks.test_for("README.md"))

    def test_import_keys_are_declared_types(self):
        p = Project()
        try:
            p.write("Demo/User.swift", "import Foundation\n\npublic struct User: Codable {}\nextension UserStore {}\n"
                                       "private struct Hidden {}\nfileprivate struct AlsoHidden {}\nenum ID {}\n  struct Nested {}\n"
                                       "protocol UserRepository {}\n")
            self.assertEqual(checks.import_keys(p.root, "Demo/User.swift"), ["User", "UserRepository"])
            p.write("Demo/free.swift", "func f() {}\n")
            self.assertEqual(checks.import_keys(p.root, "Demo/free.swift"), ["Demo/free.swift"])
            # 남의 타입 extension 만 있는 파일은 "Date" 가 든 테스트 전부가 아니라 짝 경로로만 연결된다
            p.write("Demo/Common/Date+Format.swift", "import Foundation\nextension Date {\n  var short: String { \"\" }\n}\n")
            self.assertEqual(checks.import_keys(p.root, "Demo/Common/Date+Format.swift"), ["Demo/Common/Date+Format.swift"])
        finally:
            p.tmp.cleanup()

    def test_suites_in_test_file(self):
        text = ("import Testing\nimport XCTest\n@testable import Demo\n\n"
                "@Suite(\"사용자\") struct UserTests {\n  @Test func a() {}\n}\n"
                "final class LegacyTests: XCTestCase {}\n"
                "@MainActor\nstruct ViewModelTests {\n  @Test func b() {}\n}\n"
                "private final class StubURLProtocol: URLProtocol {}\n")
        self.assertEqual(xctest.suites_in(text), ["UserTests", "LegacyTests", "ViewModelTests"])
        self.assertEqual(xctest.suites_in("struct Helper {}\n"), [])

    def test_swift_imports_do_not_change_test_body(self):
        tdd = load(TEMPLATE / "scripts/tdd.py", "tdd_under_test")
        a = "import Testing\n@testable import Demo\n@Suite struct T {\n  @Test func f() {}\n}\n"
        b = "import Testing\nimport Foundation\n@testable import DemoCore\n@Suite struct T { @Test func f() {} }\n"
        c = ("@preconcurrency import Foundation\npublic import Testing\ninternal import struct Demo.User\n"
             "@testable import Demo // 앱 모듈\n@Suite struct T {\n  @Test func f() {}\n}\n")
        self.assertEqual(tdd.body(a), tdd.body(b))
        self.assertEqual(tdd.body(a), tdd.body(c))
        self.assertNotEqual(tdd.body(a), tdd.body(a.replace("f()", "g()")))


class XcresultTest(unittest.TestCase):
    def test_suite_key_is_type_name_not_display_name(self):
        data = {"testNodes": [{"nodeType": "Test Plan", "children": [
            {"nodeType": "Unit test bundle", "name": "DemoTests", "children": [
                {"nodeType": "Test Suite", "name": "표시 이름 스위트", "result": "Failed",
                 "nodeIdentifierURL": "test://com.apple.xcode/Demo/DemoTests/NamedTests", "children": [
                     {"nodeType": "Test Case", "name": "표시 이름 테스트", "result": "Failed", "children": [
                         {"nodeType": "Failure Message", "name": "NamedTests.swift:5: Expectation failed"}]}]},
                {"nodeType": "Test Suite", "name": "LegacyTests", "result": "Passed",
                 "nodeIdentifierURL": "test://com.apple.xcode/Demo/DemoTests/LegacyTests"}]}]}]}
        original = xctest._json
        xctest._json = lambda args, root: data
        try:
            got = xctest.outcomes("x.xcresult", ".")
        finally:
            xctest._json = original
        self.assertEqual(got[("DemoTests", "NamedTests")], ("fail", ["NamedTests.swift:5: Expectation failed"]))
        self.assertEqual(got[("DemoTests", "LegacyTests")][0], "pass")

    def test_helper_file_without_suites_leaves_no_result(self):
        p = Project()
        try:
            p.write("DemoTests/Mocks/MockUserRepository.swift", "@testable import Demo\nfinal class MockUserRepository: UserRepository {}\n")
            self.assertEqual(xctest.run(p.root, ["DemoTests/Mocks/MockUserRepository.swift"]), {})
            p.write("DemoTests/IndentedTests.swift", "import Testing\n#if canImport(UIKit)\n  @Suite struct IndentedTests {\n    @Test func a() {}\n  }\n#endif\n")
            self.assertEqual(xctest.run(p.root, ["DemoTests/IndentedTests.swift"]), {"DemoTests/IndentedTests.swift": "load_error"})
        finally:
            p.tmp.cleanup()

    def test_synchronized_paths_with_nested_block(self):
        text = ("\t\tAAAAAAAAAAAAAAAAAAAAAAAA /* DemoTests */ = {\n\t\t\tisa = PBXFileSystemSynchronizedRootGroup;\n"
                "\t\t\texplicitFileTypes = {\n\t\t\t};\n\t\t\texplicitFolders = (\n\t\t\t);\n"
                "\t\t\tpath = DemoTests;\n\t\t\tsourceTree = \"<group>\";\n\t\t};\n"
                "\t\tBBBBBBBBBBBBBBBBBBBBBBBB /* Old */ = {\n\t\t\tisa = PBXGroup;\n\t\t\tpath = Old;\n\t\t};\n")
        self.assertEqual(xctest.synchronized_paths(text), {"DemoTests"})


class NewAppTest(unittest.TestCase):
    def test_generates_synchronized_project_and_refuses_overwrite(self):
        p = Project()
        try:
            out = new_app(p, "Walk", "--ios", "17.0", "--swift", "6", "--tests", "xctest").stdout
            self.assertIn("Walk 골격", out)
            pbx = (p.root / "Walk.xcodeproj/project.pbxproj").read_text()
            self.assertEqual(pbx.count("isa = PBXFileSystemSynchronizedRootGroup;"), 2)
            self.assertIn("IPHONEOS_DEPLOYMENT_TARGET = 17.0;", pbx)
            self.assertIn("SWIFT_VERSION = 6.0;", pbx)
            self.assertIn("PRODUCT_BUNDLE_IDENTIFIER = com.example.Walk;", pbx)
            self.assertTrue((p.root / "Walk.xcodeproj/xcshareddata/xcschemes/Walk.xcscheme").is_file())
            self.assertIn("XCTestCase", (p.root / "WalkTests/WalkTests.swift").read_text())
            if shutil.which("plutil"):
                p.run("plutil", "-lint", "Walk.xcodeproj/project.pbxproj")
            r = p.run(sys.executable, ".harness/core/packs/ios/tools/new_app.py", "--name", "Walk", "--org", "com.example", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("이미 있다", r.stderr)
            r = p.run(sys.executable, ".harness/core/packs/ios/tools/new_app.py", "--name", "walk app", "--org", "com.example", check=False)
            self.assertNotEqual(r.returncode, 0)
        finally:
            p.tmp.cleanup()

    def test_prepare_registers_new_tests_in_classic_target(self):
        """tdd ci 의 변경 전 worktree — 얹은 새 테스트를 등록해야 실행된다 (안 하면 늘 load_error = 가짜 RED)."""
        p = Project()
        try:
            new_app(p)
            pbx = make_classic_tests(p)
            p.commit("chore: classic", verify=False)
            p.write("DemoTests/NewTests.swift", "import XCTest\nfinal class NewTests: XCTestCase {}\n")
            p.write("DemoTests/Mocks/Stub.swift", "struct Stub {}\n")
            checks.prepare(p.root)
            text = pbx.read_text()
            self.assertIn("/* NewTests.swift in Sources */", text)
            self.assertIn("/* Stub.swift in Sources */", text)
            if shutil.which("plutil"):
                p.run("plutil", "-lint", str(pbx))
            checks.prepare(p.root)  # 다시 해도 같다
            self.assertEqual(pbx.read_text().count("/* NewTests.swift in Sources */"), 2)  # PBXBuildFile + Sources 단계
        finally:
            p.tmp.cleanup()

    def test_register_tool_skips_synchronized_target(self):
        p = Project()
        try:
            new_app(p)
            p.write("DemoTests/ATests.swift", "import Testing\n")
            out = p.run(sys.executable, ".harness/core/packs/ios/tools/add_test_file.py", "DemoTests/ATests.swift").stdout
            self.assertIn("폴더 동기화", out)
        finally:
            p.tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
