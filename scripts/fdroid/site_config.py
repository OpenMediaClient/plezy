"""Prepare F-Droid metadata for the verified release and Pages website."""

import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
SITE_URL = json.loads((PROJECT_DIR / "website/site.json").read_text(encoding="utf-8"))["url"].rstrip("/")
REPOSITORY_URL = f"{SITE_URL}/fdroid/repo"
PUBLISHED_STATE_URL = f"{SITE_URL}/fdroid/status.json"


def prepare_repository(workspace: Path, metadata_path: Path, manifest_path: Path) -> None:
    # The release fetcher also imports the URLs before F-Droid tooling is installed.
    import yaml
    from fdroidserver.common import default_config

    config_path = workspace / "config.yml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    app = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    config["repo_url"] = REPOSITORY_URL
    app["WebSite"] = SITE_URL + "/"

    notes = manifest["release"].get("notes", "")
    if notes:
        # fdroidserver reads the versioned files only for registered Builds.
        changelogs = metadata_path.with_suffix("") / "en-US" / "changelogs"
        changelogs.mkdir(parents=True, exist_ok=True)
        builds = {build["versionCode"]: build for build in app.get("Builds", [])}
        for apk in manifest["apks"]:
            code = apk["version_code"]
            builds.setdefault(code, {"versionCode": code, "versionName": apk["version_name"]})
            (changelogs / f"{code}.txt").write_text(notes, encoding="utf-8")
        app["Builds"] = [builds[code] for code in sorted(builds)]

        limits = {**default_config["char_limits"], **config.get("char_limits", {})}
        limits["whatsNew"] = max(limits["whatsNew"], len(notes))
        config["char_limits"] = limits

    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    metadata_path.write_text(yaml.safe_dump(app, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    prepare_repository(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
