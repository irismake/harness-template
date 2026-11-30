#!/usr/bin/env python3
"""
SwiftUI 앱 골격을 만든다 — Xcode 를 열지 않고 `.xcodeproj` (objectVersion 77, 폴더 동기화) 를 생성한다.

사용 (프로젝트 루트에서):
  python3 .harness/core/packs/ios/tools/new_app.py --name MyApp --org com.example [--ios 18.0] [--swift 5|6] [--tests swift-testing|xctest]

만드는 것 (이미 있으면 멈춘다)
  <Name>.xcodeproj/                         앱 타깃 + 유닛 테스트 타깃 (호스트 앱), 공유 scheme
  <Name>/<Name>App.swift · ContentView.swift · Assets.xcassets
  <Name>Tests/<Name>Tests.swift              스모크 테스트 (앱을 불러온다)

두 타깃 모두 폴더 동기화(PBXFileSystemSynchronizedRootGroup)라 파일을 추가해도 pbxproj 를 고칠 필요가 없다.
--swift 5 는 Xcode 26 새 프로젝트 기본값과 같다 (Swift 5 모드 · 기본 격리 MainActor · Approachable Concurrency).
--swift 6 은 Swift 6 언어 모드(엄격한 동시성 검사)에 같은 기본 격리를 쓴다.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


def oid(name, key):
    return hashlib.sha1(f"{name}:{key}".encode()).hexdigest().upper()[:24]


def settings_block(entries, indent="\t\t\t\t"):
    lines = []
    for k, v in entries:
        if isinstance(v, list):
            lines.append(f"{indent}{k} = (")
            lines += [f"{indent}\t{_q(x)}," for x in v]
            lines.append(f"{indent});")
        else:
            lines.append(f"{indent}{k} = {_q(v)};")
    return "\n".join(lines)


def _q(v):
    v = str(v)
    return v if re.fullmatch(r"[A-Za-z0-9_./]+", v) else '"' + v.replace('"', '\\"') + '"'


def pbxproj(name, org, ios, swift):
    i = {k: oid(name, k) for k in (
        "project", "main", "products", "app", "tests", "app_ref", "tests_ref", "app_group", "tests_group",
        "app_sources", "app_frameworks", "app_resources", "tests_sources", "tests_frameworks", "tests_resources",
        "proxy", "dep", "proj_list", "proj_debug", "proj_release", "app_list", "app_debug", "app_release",
        "tests_list", "tests_debug", "tests_release")}
    bundle = f"{org}.{name}"
    swift_settings = [("SWIFT_VERSION", "5.0" if swift == "5" else "6.0"),
                      ("SWIFT_DEFAULT_ACTOR_ISOLATION", "MainActor"),
                      ("SWIFT_APPROACHABLE_CONCURRENCY", "YES"),
                      ("SWIFT_UPCOMING_FEATURE_MEMBER_IMPORT_VISIBILITY", "YES")]
    common = [
        ("ALWAYS_SEARCH_USER_PATHS", "NO"),
        ("ASSETCATALOG_COMPILER_GENERATE_SWIFT_ASSET_SYMBOL_EXTENSIONS", "YES"),
        ("CLANG_ENABLE_MODULES", "YES"),
        ("CLANG_ENABLE_OBJC_ARC", "YES"),
        ("COPY_PHASE_STRIP", "NO"),
        ("ENABLE_STRICT_OBJC_MSGSEND", "YES"),
        ("ENABLE_USER_SCRIPT_SANDBOXING", "YES"),
        ("GCC_C_LANGUAGE_STANDARD", "gnu17"),
        ("IPHONEOS_DEPLOYMENT_TARGET", ios),
        ("LOCALIZATION_PREFERS_STRING_CATALOGS", "YES"),
        ("SDKROOT", "iphoneos"),
        ("STRING_CATALOG_GENERATE_SYMBOLS", "YES"),
    ]
    proj_debug = common + [
        ("DEBUG_INFORMATION_FORMAT", "dwarf"),
        ("ENABLE_TESTABILITY", "YES"),
        ("GCC_DYNAMIC_NO_PIC", "NO"),
        ("GCC_OPTIMIZATION_LEVEL", "0"),
        ("GCC_PREPROCESSOR_DEFINITIONS", ["DEBUG=1", "$(inherited)"]),
        ("MTL_ENABLE_DEBUG_INFO", "INCLUDE_SOURCE"),
        ("ONLY_ACTIVE_ARCH", "YES"),
        ("SWIFT_ACTIVE_COMPILATION_CONDITIONS", "DEBUG $(inherited)"),
        ("SWIFT_OPTIMIZATION_LEVEL", "-Onone"),
    ]
    proj_release = common + [
        ("DEBUG_INFORMATION_FORMAT", "dwarf-with-dsym"),
        ("ENABLE_NS_ASSERTIONS", "NO"),
        ("MTL_ENABLE_DEBUG_INFO", "NO"),
        ("SWIFT_COMPILATION_MODE", "wholemodule"),
        ("VALIDATE_PRODUCT", "YES"),
    ]
    app = [
        ("ASSETCATALOG_COMPILER_APPICON_NAME", "AppIcon"),
        ("ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME", "AccentColor"),
        ("CODE_SIGN_STYLE", "Automatic"),
        ("CURRENT_PROJECT_VERSION", "1"),
        ("ENABLE_PREVIEWS", "YES"),
        ("GENERATE_INFOPLIST_FILE", "YES"),
        ("INFOPLIST_KEY_CFBundleDisplayName", name),
        ("INFOPLIST_KEY_UIApplicationSceneManifest_Generation", "YES"),
        ("INFOPLIST_KEY_UIApplicationSupportsIndirectInputEvents", "YES"),
        ("INFOPLIST_KEY_UILaunchScreen_Generation", "YES"),
        ("INFOPLIST_KEY_UISupportedInterfaceOrientations", "UIInterfaceOrientationPortrait"),
        ("LD_RUNPATH_SEARCH_PATHS", ["$(inherited)", "@executable_path/Frameworks"]),
        ("MARKETING_VERSION", "1.0"),
        ("PRODUCT_BUNDLE_IDENTIFIER", bundle),
        ("PRODUCT_NAME", "$(TARGET_NAME)"),
        ("SWIFT_EMIT_LOC_STRINGS", "YES"),
        *swift_settings,
        ("TARGETED_DEVICE_FAMILY", "1"),
    ]
    tests = [
        ("BUNDLE_LOADER", "$(TEST_HOST)"),
        ("CODE_SIGN_STYLE", "Automatic"),
        ("CURRENT_PROJECT_VERSION", "1"),
        ("GENERATE_INFOPLIST_FILE", "YES"),
        ("MARKETING_VERSION", "1.0"),
        ("PRODUCT_BUNDLE_IDENTIFIER", f"{bundle}Tests"),
        ("PRODUCT_NAME", "$(TARGET_NAME)"),
        ("SWIFT_EMIT_LOC_STRINGS", "NO"),
        *swift_settings,
        ("TARGETED_DEVICE_FAMILY", "1"),
        ("TEST_HOST", f"$(BUILT_PRODUCTS_DIR)/{name}.app/$(BUNDLE_EXECUTABLE_FOLDER_PATH)/{name}"),
    ]

    def config(key, label, entries):
        return (f"\t\t{i[key]} /* {label} */ = {{\n\t\t\tisa = XCBuildConfiguration;\n\t\t\tbuildSettings = {{\n"
                f"{settings_block(sorted(entries))}\n\t\t\t}};\n\t\t\tname = {label};\n\t\t}};\n")

    def config_list(key, owner, debug, release):
        return (f"\t\t{i[key]} /* Build configuration list for {owner} */ = {{\n\t\t\tisa = XCConfigurationList;\n"
                f"\t\t\tbuildConfigurations = (\n\t\t\t\t{i[debug]} /* Debug */,\n\t\t\t\t{i[release]} /* Release */,\n\t\t\t);\n"
                f"\t\t\tdefaultConfigurationIsVisible = 0;\n\t\t\tdefaultConfigurationName = Release;\n\t\t}};\n")

    def phase(key, isa, label):
        return (f"\t\t{i[key]} /* {label} */ = {{\n\t\t\tisa = {isa};\n\t\t\tbuildActionMask = 2147483647;\n"
                f"\t\t\tfiles = (\n\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};\n")

    def target(key, tname, phases, deps, group, ref, product, ptype, lst):
        dep_lines = "".join(f"\t\t\t\t{i[d]} /* PBXTargetDependency */,\n" for d in deps)
        phase_lines = "".join(f"\t\t\t\t{i[p]} /* {label} */,\n" for p, label in phases)
        return (f"\t\t{i[key]} /* {tname} */ = {{\n\t\t\tisa = PBXNativeTarget;\n"
                f"\t\t\tbuildConfigurationList = {i[lst]} /* Build configuration list for PBXNativeTarget \"{tname}\" */;\n"
                f"\t\t\tbuildPhases = (\n{phase_lines}\t\t\t);\n\t\t\tbuildRules = (\n\t\t\t);\n"
                f"\t\t\tdependencies = (\n{dep_lines}\t\t\t);\n"
                f"\t\t\tfileSystemSynchronizedGroups = (\n\t\t\t\t{i[group]} /* {tname} */,\n\t\t\t);\n"
                f"\t\t\tname = {tname};\n\t\t\tpackageProductDependencies = (\n\t\t\t);\n\t\t\tproductName = {tname};\n"
                f"\t\t\tproductReference = {i[ref]} /* {product} */;\n\t\t\tproductType = \"{ptype}\";\n\t\t}};\n")

    t = f"{name}Tests"
    return f"""// !$*UTF8*$!
{{
	archiveVersion = 1;
	classes = {{
	}};
	objectVersion = 77;
	objects = {{

/* Begin PBXContainerItemProxy section */
		{i['proxy']} /* PBXContainerItemProxy */ = {{
			isa = PBXContainerItemProxy;
			containerPortal = {i['project']} /* Project object */;
			proxyType = 1;
			remoteGlobalIDString = {i['app']};
			remoteInfo = {name};
		}};
/* End PBXContainerItemProxy section */

/* Begin PBXFileReference section */
		{i['app_ref']} /* {name}.app */ = {{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = {name}.app; sourceTree = BUILT_PRODUCTS_DIR; }};
		{i['tests_ref']} /* {t}.xctest */ = {{isa = PBXFileReference; explicitFileType = wrapper.cfbundle; includeInIndex = 0; path = {t}.xctest; sourceTree = BUILT_PRODUCTS_DIR; }};
/* End PBXFileReference section */

/* Begin PBXFileSystemSynchronizedRootGroup section */
		{i['app_group']} /* {name} */ = {{
			isa = PBXFileSystemSynchronizedRootGroup;
			path = {name};
			sourceTree = "<group>";
		}};
		{i['tests_group']} /* {t} */ = {{
			isa = PBXFileSystemSynchronizedRootGroup;
			path = {t};
			sourceTree = "<group>";
		}};
/* End PBXFileSystemSynchronizedRootGroup section */

/* Begin PBXFrameworksBuildPhase section */
{phase('app_frameworks', 'PBXFrameworksBuildPhase', 'Frameworks')}{phase('tests_frameworks', 'PBXFrameworksBuildPhase', 'Frameworks')}/* End PBXFrameworksBuildPhase section */

/* Begin PBXGroup section */
		{i['main']} = {{
			isa = PBXGroup;
			children = (
				{i['app_group']} /* {name} */,
				{i['tests_group']} /* {t} */,
				{i['products']} /* Products */,
			);
			sourceTree = "<group>";
		}};
		{i['products']} /* Products */ = {{
			isa = PBXGroup;
			children = (
				{i['app_ref']} /* {name}.app */,
				{i['tests_ref']} /* {t}.xctest */,
			);
			name = Products;
			sourceTree = "<group>";
		}};
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
{target('app', name, [('app_sources', 'Sources'), ('app_frameworks', 'Frameworks'), ('app_resources', 'Resources')], [], 'app_group', 'app_ref', f'{name}.app', 'com.apple.product-type.application', 'app_list')}{target('tests', t, [('tests_sources', 'Sources'), ('tests_frameworks', 'Frameworks'), ('tests_resources', 'Resources')], ['dep'], 'tests_group', 'tests_ref', f'{t}.xctest', 'com.apple.product-type.bundle.unit-test', 'tests_list')}/* End PBXNativeTarget section */

/* Begin PBXProject section */
		{i['project']} /* Project object */ = {{
			isa = PBXProject;
			attributes = {{
				BuildIndependentTargetsInParallel = 1;
				LastSwiftUpdateCheck = 2600;
				LastUpgradeCheck = 2600;
				TargetAttributes = {{
					{i['app']} = {{
						CreatedOnToolsVersion = 26.0;
					}};
					{i['tests']} = {{
						CreatedOnToolsVersion = 26.0;
						TestTargetID = {i['app']};
					}};
				}};
			}};
			buildConfigurationList = {i['proj_list']} /* Build configuration list for PBXProject "{name}" */;
			developmentRegion = ko;
			hasScannedForEncodings = 0;
			knownRegions = (
				ko,
				Base,
			);
			mainGroup = {i['main']};
			minimizedProjectReferenceProxies = 1;
			preferredProjectObjectVersion = 77;
			productRefGroup = {i['products']} /* Products */;
			projectDirPath = "";
			projectRoot = "";
			targets = (
				{i['app']} /* {name} */,
				{i['tests']} /* {t} */,
			);
		}};
/* End PBXProject section */

/* Begin PBXResourcesBuildPhase section */
{phase('app_resources', 'PBXResourcesBuildPhase', 'Resources')}{phase('tests_resources', 'PBXResourcesBuildPhase', 'Resources')}/* End PBXResourcesBuildPhase section */

/* Begin PBXSourcesBuildPhase section */
{phase('app_sources', 'PBXSourcesBuildPhase', 'Sources')}{phase('tests_sources', 'PBXSourcesBuildPhase', 'Sources')}/* End PBXSourcesBuildPhase section */

/* Begin PBXTargetDependency section */
		{i['dep']} /* PBXTargetDependency */ = {{
			isa = PBXTargetDependency;
			target = {i['app']} /* {name} */;
			targetProxy = {i['proxy']} /* PBXContainerItemProxy */;
		}};
/* End PBXTargetDependency section */

/* Begin XCBuildConfiguration section */
{config('proj_debug', 'Debug', proj_debug)}{config('proj_release', 'Release', proj_release)}{config('app_debug', 'Debug', app)}{config('app_release', 'Release', app)}{config('tests_debug', 'Debug', tests)}{config('tests_release', 'Release', tests)}/* End XCBuildConfiguration section */

/* Begin XCConfigurationList section */
{config_list('proj_list', f'PBXProject "{name}"', 'proj_debug', 'proj_release')}{config_list('app_list', f'PBXNativeTarget "{name}"', 'app_debug', 'app_release')}{config_list('tests_list', f'PBXNativeTarget "{t}"', 'tests_debug', 'tests_release')}/* End XCConfigurationList section */
	}};
	rootObject = {i['project']} /* Project object */;
}}
""", i


def scheme(name, i):
    t = f"{name}Tests"
    ref = (f'BuildableIdentifier = "primary" BlueprintIdentifier = "{i["app"]}" BuildableName = "{name}.app" '
           f'BlueprintName = "{name}" ReferencedContainer = "container:{name}.xcodeproj"')
    tref = (f'BuildableIdentifier = "primary" BlueprintIdentifier = "{i["tests"]}" BuildableName = "{t}.xctest" '
            f'BlueprintName = "{t}" ReferencedContainer = "container:{name}.xcodeproj"')
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion = "2600" version = "1.7">
   <BuildAction parallelizeBuildables = "YES" buildImplicitDependencies = "YES">
      <BuildActionEntries>
         <BuildActionEntry buildForTesting = "YES" buildForRunning = "YES" buildForProfiling = "YES" buildForArchiving = "YES" buildForAnalyzing = "YES">
            <BuildableReference {ref}>
            </BuildableReference>
         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction buildConfiguration = "Debug" selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv = "YES" shouldAutocreateTestPlan = "YES">
      <Testables>
         <TestableReference skipped = "NO" parallelizable = "YES">
            <BuildableReference {tref}>
            </BuildableReference>
         </TestableReference>
      </Testables>
   </TestAction>
   <LaunchAction buildConfiguration = "Debug" selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle = "0" useCustomWorkingDirectory = "NO" ignoresPersistentStateOnLaunch = "NO" debugDocumentVersioning = "YES" debugServiceExtension = "internal" allowLocationSimulation = "YES">
      <BuildableProductRunnable runnableDebuggingMode = "0">
         <BuildableReference {ref}>
         </BuildableReference>
      </BuildableProductRunnable>
   </LaunchAction>
   <ProfileAction buildConfiguration = "Release" shouldUseLaunchSchemeArgsEnv = "YES" savedToolIdentifier = "" useCustomWorkingDirectory = "NO" debugDocumentVersioning = "YES">
      <BuildableProductRunnable runnableDebuggingMode = "0">
         <BuildableReference {ref}>
         </BuildableReference>
      </BuildableProductRunnable>
   </ProfileAction>
   <AnalyzeAction buildConfiguration = "Debug">
   </AnalyzeAction>
   <ArchiveAction buildConfiguration = "Release" revealArchiveInOrganizer = "YES">
   </ArchiveAction>
</Scheme>
"""


def sources(name, tests):
    files = {
        f"{name}/{name}App.swift": f"""import SwiftUI

@main
struct {name}App: App {{
  var body: some Scene {{
    WindowGroup {{
      ContentView()
    }}
  }}
}}
""",
        f"{name}/ContentView.swift": f"""import SwiftUI

struct ContentView: View {{
  var body: some View {{
    Text("{name}")
  }}
}}

#Preview {{
  ContentView()
}}
""",
        f"{name}/Assets.xcassets/Contents.json": json.dumps({"info": {"author": "xcode", "version": 1}}, indent=2) + "\n",
        f"{name}/Assets.xcassets/AccentColor.colorset/Contents.json":
            json.dumps({"colors": [{"idiom": "universal"}], "info": {"author": "xcode", "version": 1}}, indent=2) + "\n",
        f"{name}/Assets.xcassets/AppIcon.appiconset/Contents.json":
            json.dumps({"images": [{"idiom": "universal", "platform": "ios", "size": "1024x1024"}],
                        "info": {"author": "xcode", "version": 1}}, indent=2) + "\n",
    }
    if tests == "xctest":
        files[f"{name}Tests/{name}Tests.swift"] = f"""// 스모크 테스트 — 앱 모듈을 불러와 첫 화면을 만들 수 있는지 고정한다.
import XCTest
@testable import {name}

final class {name}Tests: XCTestCase {{
  func test_첫_화면을_만든다() {{
    _ = ContentView()
  }}
}}
"""
    else:
        files[f"{name}Tests/{name}Tests.swift"] = f"""// 스모크 테스트 — 앱 모듈을 불러와 첫 화면을 만들 수 있는지 고정한다.
import Testing
@testable import {name}

@Suite struct {name}Tests {{
  @Test func 첫_화면을_만든다() {{
    _ = ContentView()
  }}
}}
"""
    return files


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", required=True, help="앱 · 타깃 · 모듈 이름 (UpperCamelCase)")
    p.add_argument("--org", required=True, help="번들 ID 앞부분 (예: com.example)")
    p.add_argument("--ios", default="18.0", help="최소 iOS 버전 (기본 18.0)")
    p.add_argument("--swift", choices=["5", "6"], default="5", help="Swift 언어 모드 (기본 5 — Xcode 26 새 프로젝트와 같다)")
    p.add_argument("--tests", choices=["swift-testing", "xctest"], default="swift-testing")
    p.add_argument("--root", default=".", help="프로젝트 루트 (기본 현재 폴더)")
    a = p.parse_args()
    if not re.fullmatch(r"[A-Z][A-Za-z0-9]*", a.name):
        sys.exit("--name 은 UpperCamelCase 영문 · 숫자만 (모듈 이름이 된다)")
    if not re.fullmatch(r"[A-Za-z][\w-]*(\.[A-Za-z][\w-]*)+", a.org):
        sys.exit("--org 는 역도메인 형식 (예: com.example)")
    if not re.fullmatch(r"\d+\.\d+", a.ios):
        sys.exit("--ios 는 <주>.<부> 형식 (예: 18.0)")
    root = Path(a.root).resolve()
    proj = root / f"{a.name}.xcodeproj"
    targets = [proj, root / a.name, root / f"{a.name}Tests"]
    if any(t.exists() for t in targets):
        sys.exit(f"이미 있다: {', '.join(t.name for t in targets if t.exists())} — 골격은 빈 폴더에만 만든다")

    text, ids = pbxproj(a.name, a.org, a.ios, a.swift)
    files = {f"{a.name}.xcodeproj/project.pbxproj": text,
             f"{a.name}.xcodeproj/xcshareddata/xcschemes/{a.name}.xcscheme": scheme(a.name, ids),
             **sources(a.name, a.tests)}
    for rel, body in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)
        print(f"  + {rel}")
    print(f"✓ {a.name} 골격 (iOS {a.ios} · Swift {a.swift} 모드 · {a.tests}) — 번들 ID {a.org}.{a.name}")


if __name__ == "__main__":
    main()
