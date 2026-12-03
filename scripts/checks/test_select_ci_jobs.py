import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from select_ci_jobs import ALL_CHECKS, APPLE, main, select_checks


APP_JOBS = {
    "analyze", "test", "android-test", "linux-native-test", "linux-packages",
    "windows-native-test", "iOS", "macOS", "tvOS",
}
NATIVE_FORMAT_FILES = frozenset({
    "macos/Runner/Fixture.swift",
    "ios/RunnerTests/Fixture.swift",
    "shared/apple/DeepLink/Fixture.swift",
    "shared/apple/AppIcon/AppIconPlugin.swift",
    "windows/runner/fixture.cpp",
    "linux/runner/fixture.cc",
    "linux/runner/mpv/plane_geometry_test.cc",
    "shared/mpv/mpv_player_common_test.cpp",
})


class SelectCiJobsTest(unittest.TestCase):
    def test_scopes_single_area_changes(self):
        cases = {
            "README.md": set(),
            "assets/fdroid-badge.png": set(),
            "assets/flatpak-badge.svg": set(),
            "assets/readme-showcase.webp": set(),
            "assets/readme_icons/playback.svg": set(),
            "lib/i18n/pt-PT.i18n.json": {"analyze", "test"},
            "macos/Runner/Fixture.swift": {"macOS", "native-format"},
            "ios/RunnerTests/Fixture.swift": {"iOS", "native-format"},
            "shared/apple/DeepLink/Fixture.swift": {*APPLE, "native-format"},
            "shared/apple/AppIcon/AppIconPlugin.swift": {"iOS", "tvOS", "native-format"},
            "ios/Runner.xcodeproj/project.pbxproj": {"iOS"},
            "macos/Runner.xcodeproj/project.pbxproj": {"macOS"},
            "scripts/refresh_apple_spm.sh": {"iOS", "macOS"},
            "tvos/RunnerTests/README.md": {"analyze", "tvOS"},
            "tvos/scripts/fetch_engine.sh": {"analyze", "tvOS"},
            "windows/build-installer.ps1": {"analyze"},
            "windows/CMakeLists.txt": {"analyze", "windows-native-test"},
            "windows/runner/fixture.cpp": {"windows-native-test", "native-format"},
            "linux/runner/fixture.cc": {"linux-native-test", "linux-packages", "native-format"},
            "linux/runner/mpv/plane_geometry_test.cc": {"linux-native-test", "native-format"},
            "shared/mpv/mpv_player_common_test.cpp": {"linux-native-test", "windows-native-test", "native-format"},
            "linux/flutter/generated_plugin_registrant.cc": {"linux-native-test", "linux-packages"},
            "tvos/Runner/Plugins/shared_preferences_foundation/SharedPreferencesPlugin.swift": {"tvOS"},
            "android/build.gradle.kts": {"analyze", "android-test"},
            "packages/shared_preferences_linux/pubspec.lock": {"test"},
            "packages/shared_preferences_windows/pubspec.lock": {"test"},
            "packages/shared_preferences_linux/test/shared_preferences_linux_async_test.dart": {"test"},
            "packages/shared_preferences_windows/test/shared_preferences_windows_async_test.dart": {"test"},
            "packages/saf_util/pubspec.lock": {"analyze"},
            "packages/wakelock_plus/pubspec.lock": {"analyze", "test"},
            "linux/runner/wayland/.clang-format": {"native-format"},
            "linux/packaging/rpm/plezy.spec": {"analyze", "linux-packages"},
            "linux/packaging/flatpak/upload-repo.py": {"flatpak"},
            "website/site.json": {"website"},
            "server/go.mod": {"server"},
            "server/relay_protocol_gen.go": {"analyze", "server"},
            "server/Dockerfile": {"server"},
            "server/docker-compose.yml": {"server"},
            "scripts/codegen/test_generate_relay_protocol.py": {"analyze"},
            "scripts/fetch_linux_libmpv.py": {"analyze", "linux-packages"},
            "scripts/test_fetch_linux_libmpv.py": {"analyze"},
            "scripts/format_native.sh": {"analyze", "native-format"},
            "scripts/checks/check_analyzer.dart": {"analyze", "test"},
            "scripts/release/test_deploy.py": {"analyze", "flatpak"},
            "scripts/release/upload_symbols.dart": {"analyze", "test"},
            "scripts/release/symbol_cli.dart": {"analyze", "test"},
            "packages/wakelock_plus/lib/assets/no_sleep.js": {"analyze", "test"},
            "packages/wakelock_plus/lib/src/wakelock_plus_windows_plugin.dart": {"analyze", "test", "windows-native-test"},
            "packages/wakelock_plus/ios/wakelock_plus.podspec": {"analyze", "test", "iOS", "tvOS"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(self.select(path), expected)

    def test_ios_sources_compiled_by_tvos_run_both_checks(self):
        paths = (
            "ios/Runner/MpvPlayer/MpvPlayerCore.swift",
            "ios/Runner/MpvPlayer/MpvPlayerPlugin.swift",
            "ios/Runner/MpvPlayer/MpvPipController.swift",
            "ios/Runner/VideoDecodeCapabilitiesPlugin.swift",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(select_checks([path], frozenset({path})), {"iOS", "tvOS", "native-format"})

    def test_saf_util_jvm_tests_skip_dart_checks(self):
        kotlin_path = "packages/saf_util/android/src/{}/kotlin/com/fluttercavalry/saf_util/{}"
        self.assertEqual(self.select(kotlin_path.format("test", "SafUtilPluginTest.kt")), {"android-test"})
        self.assertEqual(
            self.select(kotlin_path.format("main", "SafUtilPlugin.kt")),
            {"analyze", "test", "android-test"},
        )

    def test_native_assets_run_the_flutter_contract_tests(self):
        android_paths = (
            "android/app/src/main/AndroidManifest.xml",
            "android/app/src/main/res/xml/network_security_config.xml",
            "android/app/src/main/res/mipmap-anydpi-v26/ic_launcher_alternate.xml",
            "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_alternate.webp",
            "android/app/src/main/res/drawable-xhdpi/tv_banner_alternate.webp",
            "android/app/src/main/res/drawable-xhdpi/ic_launcher_alternate_background.webp",
            "android/app/src/main/res/drawable-xxhdpi/ic_launcher_alternate_foreground.webp",
            "android/app/src/main/res/drawable-xxxhdpi/ic_launcher_alternate_monochrome.webp",
        )
        for path in android_paths:
            with self.subTest(path=path):
                self.assertEqual(self.select(path), {"analyze", "test", "android-test"})

        apple_paths = {
            "ios/Runner/AlternateAppIcons.xcassets/Alternate.appiconset/Contents.json": "iOS",
            "tvos/Runner/AlternateAppIcons.xcassets/Alternate.brandassets/Contents.json": "tvOS",
            "tvos/Runner/Info.plist": "tvOS",
        }
        for path, platform in apple_paths.items():
            with self.subTest(path=path):
                self.assertEqual(self.select(path), {"test", platform})

        self.assertEqual(
            self.select("android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png"),
            {"android-test", "website", "flatpak"},
        )

    def test_shared_application_code_and_dependencies_cover_all_platforms(self):
        cases = {
            "lib/main.dart": APP_JOBS,
            "lib/mpv/player/player_native.dart": APP_JOBS,
            "packages/wakelock_plus/lib/wakelock_plus.dart": APP_JOBS,
            "assets/plezy.png": APP_JOBS | {"flatpak"},
            "pubspec.yaml": APP_JOBS | {"dependency-check", "flatpak"},
            "pubspec.lock": APP_JOBS | {"dependency-check"},
            "mpv-build.lock.json": APP_JOBS - {"test", "linux-native-test"},
            "scripts/codegen/generate_relay_protocol.py": APP_JOBS | {"server"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(self.select(path), expected)

    def test_shared_linux_packaging_inputs_run_both_builders(self):
        paths = (
            "linux/packaging/io.github.openmediaclient.plezy.desktop",
            "linux/packaging/flatpak/io.github.openmediaclient.plezy.metainfo.xml",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.select(path), {"analyze", "linux-packages", "flatpak"})

    def test_website_checks_cover_pages_and_their_packaging_inputs(self):
        cases = {
            ".github/workflows/pages.yml": {"analyze", "website"},
            ".github/workflows/pages-on-release.yml": {"analyze", "website"},
            ".github/workflows/deploy-flatpak-downloads.yml": {"analyze", "flatpak", "website"},
            ".github/workflows/publish-flatpak.yml": {"analyze", "flatpak", "website"},
            "linux/packaging/rpm/repository.py": {"website"},
            "linux/packaging/rpm/rpm_signing.py": {"analyze", "linux-packages", "website"},
            "linux/packaging/rpm/plezy.repo": {"analyze", "linux-packages", "website"},
            "linux/packaging/rpm/RPM-GPG-KEY-plezy": {"analyze", "linux-packages", "website"},
            "linux/packaging/flatpak/config.py": {"analyze", "flatpak", "website"},
            "linux/packaging/flatpak/worker/redirect.mjs": {"flatpak", "website"},
            "scripts/pubspec_version.py": {"analyze", "linux-packages", "flatpak", "website"},
            "scripts/release/deploy.py": {"analyze", "flatpak", "website"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(self.select(path), expected)

    def test_selects_consumers_outside_changed_directory(self):
        selected = self.select(
            "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
            "relay_protocol.json",
        )
        self.assertEqual(selected, APP_JOBS | {"website", "flatpak", "server"})

    def test_workflow_and_unknown_file_changes_run_everything(self):
        for path in (".github/workflows/ci.yml", "scripts/checks/select_ci_jobs.py", "new-platform/runner.conf"):
            with self.subTest(path=path):
                self.assertEqual(self.select(path), ALL_CHECKS)

    def test_pr_output_only_includes_the_changed_apple_platform(self):
        paths = b"macos/Runner/Fixture.swift\0"
        with patch("select_ci_jobs.subprocess.check_output", side_effect=[paths, paths]) as path_commands:
            output = self.run_selector("pull_request")
        self.assertEqual(output["jobs"], ["apple-native-test", "native-format"])
        self.assertEqual(output["apple_matrix"]["include"], [{
            "platform": "macOS",
            "project_directory": "macos",
            "workspace": "macos/Runner.xcworkspace",
            "simulator_runtime": "",
            "simulator_platform": "",
            "static_destination": "platform=macOS",
        }])
        self.assertEqual(path_commands.call_args_list, [
            call(["git", "diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD", "--"]),
            call(["bash", "scripts/format_native.sh", "--list-files"]),
        ])

    def test_windows_bootstrap_only_runs_analysis_and_arm64(self):
        bootstrap = b".github/actions/setup-flutter-git/action.yml\0"
        with patch("select_ci_jobs.subprocess.check_output", side_effect=[bootstrap, b""]):
            output = self.run_selector("pull_request")

        self.assertEqual(output["jobs"], ["analyze", "windows-native-test"])
        self.assertEqual(output["windows_matrix"]["include"], [
            {"arch": "arm64", "runner": "windows-11-arm", "flutter_setup": "git"},
        ])

        with patch("select_ci_jobs.subprocess.check_output", side_effect=[bootstrap + b"lib/main.dart\0", b""]):
            output = self.run_selector("pull_request")

        self.assertEqual(set(output["jobs"]), APP_JOBS.difference(APPLE) | {"apple-native-test"})
        self.assertEqual(output["windows_matrix"]["include"], [
            {"arch": "x64", "runner": "windows-latest", "flutter_setup": "action"},
            {"arch": "arm64", "runner": "windows-11-arm", "flutter_setup": "git"},
        ])

    def test_manual_dispatch_retains_linux_packaging_opt_in(self):
        for value in ("false", "true"):
            with self.subTest(value=value):
                output = self.run_selector("workflow_dispatch", value)
                expected = ALL_CHECKS.difference(APPLE) | {"apple-native-test"}
                if value == "false":
                    expected = expected - {"linux-packages"}
                self.assertEqual(set(output["jobs"]), expected)
                self.assertEqual([entry["platform"] for entry in output["apple_matrix"]["include"]], list(APPLE))
                self.assertEqual([entry["arch"] for entry in output["windows_matrix"]["include"]], ["x64", "arm64"])

    def select(self, *paths):
        return select_checks(paths, NATIVE_FORMAT_FILES)

    def run_selector(self, event, packages="false"):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with patch.dict("os.environ", {
                "GITHUB_EVENT_NAME": event,
                "MANUAL_LINUX_PACKAGES": packages,
                "GITHUB_OUTPUT": str(output),
            }):
                main()
            lines = (line.split("=", 1) for line in output.read_text().splitlines())
            return {key: json.loads(value) for key, value in lines}


if __name__ == "__main__":
    unittest.main()
