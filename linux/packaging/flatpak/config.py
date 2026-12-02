from pathlib import Path

APP_ID = "io.github.openmediaclient.plezy"
ARCHITECTURES = {"x64": ("x86_64", 62), "arm64": ("aarch64", 183)}
BRANCH = "master"
HOMEPAGE = "https://github.com/OpenMediaClient/plezy"
PUBLIC_KEY = Path(__file__).with_name("plezy-flatpak.gpg")
REPOSITORY_URL = "https://plezy.starlitluna.com/flatpak/"
ICON_URL = f"{REPOSITORY_URL}plezy.png"
RUNTIME_REPO = "https://flathub.org/repo/flathub.flatpakrepo"
