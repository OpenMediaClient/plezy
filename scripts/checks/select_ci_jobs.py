"""Select sanity checks for the current workflow run."""

from collections.abc import Iterable
from fnmatch import fnmatchcase
import json
import os
import subprocess


APPLE = ("iOS", "macOS", "tvOS")
DART = ("analyze", "test")
ANDROID = ("android-test",)
LINUX = ("linux-native-test", "linux-packages")
WINDOWS = ("windows-native-test",)
WINDOWS_ARM64 = "windows-arm64"
APP_CHECKS = DART + ANDROID + LINUX + WINDOWS + APPLE
ALL_CHECKS = frozenset(APP_CHECKS + ("dependency-check", "server", "website", "flatpak", "release-notes-worker"))

# Each path uses the first matching rule. Include cross-platform consumers in
# that rule. New files outside known areas get the full suite by default.
PATH_RULES = (
    # The tvOS wiring check validates every non-hidden entry, including docs.
    (("tvos/RunnerTests/*",), ("analyze", "tvOS")),
    (("README.md", "*/README.md", "*/CHANGELOG.md", "CONTRIBUTING.md", "TRADEMARKS.md"), ()),
    (
        ("assets/fdroid-badge.png", "assets/flatpak-badge.svg", "assets/readme-showcase.webp", "assets/readme_icons/*"),
        (),
    ),
    ((".github/ISSUE_TEMPLATE/*", ".github/dependabot.yml", ".vscode/*"), ()),
    ((".github/workflows/pages.yml", ".github/workflows/pages-on-release.yml"), ("analyze", "website")),
    (
        (".github/workflows/deploy-flatpak-downloads.yml", ".github/workflows/publish-flatpak.yml"),
        ("analyze", "website", "flatpak"),
    ),
    ((".github/actions/setup-flutter-git/action.yml",), ("analyze", WINDOWS_ARM64)),
    ((".github/workflows/*", ".github/actions/*", ".gitattributes", ".gitignore"), ALL_CHECKS),
    (("scripts/checks/*select_ci_jobs.py",), ALL_CHECKS),
    (("scripts/format_native.sh",), ("analyze",)),
    ((".clang-format", "*/.clang-format", ".swift-format", ".editorconfig", "*/.editorconfig"), ()),
    (("pubspec.yaml",), APP_CHECKS + ("dependency-check", "flatpak")),
    (("packages/shared_preferences_linux/pubspec.lock", "packages/shared_preferences_windows/pubspec.lock"), ("test",)),
    (("packages/saf_util/pubspec.lock",), ("analyze",)),
    (("packages/wakelock_plus/pubspec.lock",), DART),
    (("pubspec.*", ".metadata", "packages/*/pubspec.*"), APP_CHECKS + ("dependency-check",)),
    (("mpv-build.lock.json",), ("analyze", "linux-packages") + ANDROID + WINDOWS + APPLE),
    (("relay_protocol.json", "scripts/codegen/generate_relay_protocol.py"), APP_CHECKS + ("server",)),
    (("scripts/codegen/test_generate_relay_protocol.py",), ("analyze",)),
    (("server/relay_protocol_gen.go",), ("analyze", "server")),
    (("server/*", "scripts/ci_server_checks.sh", ".dockerignore"), ("server",)),
    (("scripts/release/deploy.py",), ("analyze", "website", "flatpak")),
    (("scripts/release/test_deploy.py",), ("analyze", "flatpak")),
    (("scripts/release/notes-worker/*",), ("release-notes-worker",)),
    (("scripts/release/upload_symbols.dart", "scripts/release/symbol_cli.dart"), DART),
    (("website/*", "scripts/fdroid/*", "scripts/ci_website_checks.sh"), ("website",)),
    (("scripts/checks/*check_bun_audit.py",), ("analyze", "website")),
    (("android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",), ANDROID + ("website", "flatpak")),
    (
        (
            "android/app/src/main/AndroidManifest.xml",
            "android/app/src/main/res/xml/network_security_config.xml",
            "android/app/src/main/res/mipmap-anydpi-v26/ic_launcher_*.xml",
            "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_*.webp",
            "android/app/src/main/res/drawable-xhdpi/tv_banner_*.webp",
            "android/app/src/main/res/drawable-xhdpi/ic_launcher_*.webp",
            "android/app/src/main/res/drawable-xxhdpi/ic_launcher_*.webp",
            "android/app/src/main/res/drawable-xxxhdpi/ic_launcher_*.webp",
        ),
        DART + ANDROID,
    ),
    (("android/*",), ANDROID + ("analyze",)),
    # Both the iOS and tvOS targets compile these sources.
    (
        (
            "ios/Runner/MpvPlayer/MpvPlayerCore.swift",
            "ios/Runner/MpvPlayer/MpvPlayerPlugin.swift",
            "ios/Runner/MpvPlayer/MpvPipController.swift",
            "ios/Runner/VideoDecodeCapabilitiesPlugin.swift",
            "shared/apple/AppIcon/AppIconPlugin.swift",
        ),
        ("iOS", "tvOS"),
    ),
    (("shared/apple/*",), APPLE),
    (("scripts/refresh_apple_spm.sh",), ("iOS", "macOS")),
    (("ios/*Package.resolved",), ("analyze", "iOS")),
    (("macos/*Package.resolved",), ("analyze", "macOS")),
    (("tvos/Runner.xcodeproj/project.pbxproj", "tvos/scripts/fetch_engine.sh"), ("analyze", "tvOS")),
    (("ios/Runner/AlternateAppIcons.xcassets/*",), ("test", "iOS")),
    (("tvos/Runner/AlternateAppIcons.xcassets/*", "tvos/Runner/Info.plist"), ("test", "tvOS")),
    (("ios/*",), ("iOS",)),
    (("macos/*",), ("macOS",)),
    (("tvos/*",), ("tvOS",)),
    (("windows/build-installer.ps1",), ("analyze",)),
    (("windows/CMakeLists.txt", "windows/tool/*"), WINDOWS + ("analyze",)),
    (("windows/*",), WINDOWS),
    (("test/services/prefs_store_atomic_write_windows_test.dart",), WINDOWS + DART),
    (("assets/plezy.png",), APP_CHECKS + ("flatpak",)),
    (("linux/packaging/*.desktop", "linux/packaging/flatpak/*.metainfo.xml", "linux/packaging/flatpak/metadata.py"),
     ("analyze", "linux-packages", "flatpak")),
    (("scripts/pubspec_version.py",), ("analyze", "linux-packages", "flatpak", "website")),
    (("linux/packaging/flatpak/config.py",), ("analyze", "flatpak", "website")),
    (("scripts/checks/test_native_package_changelogs.py",), ("analyze", "linux-packages")),
    (("linux/packaging/flatpak/worker/redirect.mjs",), ("flatpak", "website")),
    (("linux/packaging/flatpak/*", "linux/packaging/*flatpak.py"), ("flatpak",)),
    (("linux/packaging/rpm/page.svelte", "linux/packaging/rpm/repository.py"), ("website",)),
    (
        (
            "linux/packaging/rpm/rpm_signing.py",
            "linux/packaging/rpm/plezy.repo",
            "linux/packaging/rpm/RPM-GPG-KEY-plezy",
        ),
        ("analyze", "linux-packages", "website"),
    ),
    (("linux/packaging/*", "scripts/fetch_linux_libmpv.py"), ("analyze", "linux-packages")),
    (("linux/*CMakeLists.txt",), LINUX + ("analyze",)),
    (("linux/runner/mpv/*_test.cc",), ("linux-native-test",)),
    (("linux/*",), LINUX),
    (("shared/mpv/mpv_player_common_test.cpp",), ("linux-native-test",) + WINDOWS),
    (("shared/cpp/*", "shared/mpv/*"), LINUX + WINDOWS),
    (("packages/saf_util/android/src/test/*",), ANDROID),
    (("packages/wakelock_plus/android/*", "packages/saf_util/android/*"), DART + ANDROID),
    (("packages/wakelock_plus/ios/*",), DART + ("iOS", "tvOS")),
    (("packages/wakelock_plus/macos/*", "packages/wakelock_plus/lib/src/wakelock_plus_macos_plugin.dart"), DART + ("macOS",)),
    (("packages/wakelock_plus/lib/src/wakelock_plus_linux_plugin.dart",), DART + LINUX),
    (("packages/wakelock_plus/lib/src/wakelock_plus_windows_plugin.dart",), DART + WINDOWS),
    (
        (
            "packages/wakelock_plus/lib/src/*web*",
            "packages/wakelock_plus/lib/assets/no_sleep.js",
            "packages/wakelock_plus/test/*",
        ),
        DART,
    ),
    (("packages/wakelock_plus/*",), APP_CHECKS),
    (("packages/saf_util/*", "lib/mpv/player/platform/player_android.dart"), DART + ANDROID),
    (("packages/shared_preferences_linux/test/*", "packages/shared_preferences_windows/test/*"), ("test",)),
    (("packages/shared_preferences_linux/*", "lib/mpv/player/platform/player_linux.dart"), DART + LINUX),
    (("packages/shared_preferences_windows/*", "lib/mpv/player/platform/player_windows.dart"), DART + WINDOWS),
    (("lib/i18n/*.i18n.json", "test/*", "analysis_options.yaml"), DART),
    (("lib/*", "assets/*", "slang.yaml", "build.yaml"), APP_CHECKS),
    (("scripts/codegen.sh", "scripts/codegen/*"), DART),
    (("scripts/checks/check_analyzer.dart",), DART),
    (("scripts/run_tests.sh",), DART),
    (("scripts/*", ".maestro/*", ".githooks/*", "devtools_options.yaml"), ("analyze",)),
)


def select_checks(paths: Iterable[str]) -> frozenset[str]:
    selected = set()
    for path in paths:
        for patterns, checks in PATH_RULES:
            if any(fnmatchcase(path, pattern) for pattern in patterns):
                selected.update(checks)
                break
        else:
            return ALL_CHECKS
    return frozenset(selected)


def apple_matrix(selected: frozenset[str]) -> dict[str, list[dict[str, str]]]:
    entries = []
    # Skip the iOS simulator reliability job.
    for platform in APPLE:
        if platform in selected and platform != "iOS":
            directory = platform.lower()
            simulator = "" if platform == "macOS" else platform
            entries.append({
                "platform": platform,
                "project_directory": directory,
                "workspace": f"{directory}/Runner.xcworkspace",
                "simulator_runtime": simulator,
                "simulator_platform": simulator,
                "static_destination": "" if simulator else "platform=macOS",
            })
    return {"include": entries}


def windows_matrix(selected: frozenset[str]) -> dict[str, list[dict[str, str]]]:
    entries = []
    if "windows-native-test" in selected:
        entries.append({"arch": "x64", "runner": "windows-latest", "flutter_setup": "action"})
    if selected.intersection(("windows-native-test", WINDOWS_ARM64)):
        entries.append({"arch": "arm64", "runner": "windows-11-arm", "flutter_setup": "git"})
    return {"include": entries}


def read_nul_paths(command: list[str]) -> frozenset[str]:
    paths = subprocess.check_output(command)
    return frozenset(os.fsdecode(path) for path in paths.split(b"\0") if path)


def main() -> None:
    if os.environ.get("RUN_ALL_CHECKS") == "true":
        selected = ALL_CHECKS
    elif os.environ["GITHUB_EVENT_NAME"] == "pull_request":
        # Checkout uses GitHub's PR merge commit. Its first parent is the base
        # revision, so this diff only includes the changes the PR introduces.
        paths = read_nul_paths(
            ["git", "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD", "--"]
        )
        selected = select_checks(paths)
    else:
        selected = ALL_CHECKS
        if os.environ["MANUAL_LINUX_PACKAGES"] != "true":
            selected = selected - {"linux-packages"}

    apple = apple_matrix(selected)
    windows = windows_matrix(selected)
    jobs = selected.difference(APPLE, (WINDOWS_ARM64,))
    if apple["include"]:
        jobs = jobs | {"apple-native-test"}
    if windows["include"]:
        jobs = jobs | {"windows-native-test"}
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"jobs={json.dumps(sorted(jobs))}", file=output)
        print(f"apple_matrix={json.dumps(apple)}", file=output)
        print(f"windows_matrix={json.dumps(windows)}", file=output)


if __name__ == "__main__":
    main()
