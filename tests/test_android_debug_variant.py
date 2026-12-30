"""O build debug do Android convive com o release no mesmo aparelho.

O debug usa ``applicationIdSuffix ".debug"``. Os atalhos estáticos declaram o
pacote por extenso, então o debug tem a própria cópia em ``src/debug/res``; se
ela divergir da principal em algo além do pacote, os atalhos do debug abrem o
release ou somem. O runner de instrumentação também muda de pacote.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "android" / "app"
RELEASE_ID = "com.streamworks.android"
DEBUG_ID = "com.streamworks.android.debug"


def test_debug_build_type_has_own_package() -> None:
    gradle = (APP / "build.gradle.kts").read_text(encoding="utf-8")
    debug_block = gradle.split("debug {", 1)[1].split("}", 1)[0]
    assert 'applicationIdSuffix = ".debug"' in debug_block
    assert f'applicationId = "{RELEASE_ID}"' in gradle


def test_debug_shortcuts_only_differ_by_package() -> None:
    main = (APP / "src/main/res/xml/shortcuts.xml").read_text(encoding="utf-8")
    debug = (APP / "src/debug/res/xml/shortcuts.xml").read_text(encoding="utf-8")
    release_target = f'android:targetPackage="{RELEASE_ID}"'
    debug_target = f'android:targetPackage="{DEBUG_ID}"'
    assert main.count(release_target) == 3
    assert release_target not in debug
    assert debug.count(debug_target) == 3

    def body(xml: str) -> str:
        # O comentário de cabeçalho do debug explica a cópia; o resto é igual.
        return xml.split("<shortcuts", 1)[1]

    assert body(debug).replace(debug_target, release_target) == body(main)


def test_debug_has_distinct_launcher_name() -> None:
    strings = (APP / "src/debug/res/values/strings.xml").read_text(encoding="utf-8")
    assert '<string name="app_name">StreamWorks Dev</string>' in strings


def test_instrumentation_targets_debug_test_package() -> None:
    runner = f"{DEBUG_ID}.test/androidx.test.runner.AndroidJUnitRunner"
    old_runner = f"{RELEASE_ID}.test/androidx.test.runner.AndroidJUnitRunner"
    for rel in (
        ".github/actions/android-emulator-smoke/action.yml",
        "docs/platforms/android.md",
        "docs/platforms/android-review.md",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert runner in text, rel
        assert old_runner not in text, rel
