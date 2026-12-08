"""Audit extension source tree and build & validate dist/builderpro-0.5.0.zip with Blender 5.2."""

from pathlib import Path
import re
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"
DIST = ROOT / "dist"
ZIP_PATH = DIST / "builderpro-0.5.0.zip"
BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")


def audit_source():
    for p in EXT.rglob("*"):
        rel = p.relative_to(EXT).as_posix()
        if p.suffix.lower() == ".blend":
            raise AssertionError(f"Bundled .blend asset forbidden: {rel}")
        if "auto_building" in p.name.lower():
            raise AssertionError(f"Forbidden Auto_Building file: {rel}")
        if p.suffix == ".py":
            text = p.read_text(encoding="utf-8", errors="replace")
            if re.search(r"(^|\s)(from|import)\s+Auto_Building\b", text, re.MULTILINE):
                raise AssertionError(f"Forbidden Auto_Building import in {rel}")


def main():
    audit_source()
    DIST.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    build_cmd = [
        str(BLENDER), "--factory-startup", "--command", "extension", "build",
        "--source-dir", str(EXT),
        "--output-filepath", str(ZIP_PATH),
    ]
    res = subprocess.run(build_cmd, cwd=str(ROOT), capture_output=True, text=True)
    print(res.stdout)
    if res.returncode != 0:
        print(res.stderr, file=sys.stderr)
        sys.exit(res.returncode)

    val_cmd = [str(BLENDER), "--factory-startup", "--command", "extension", "validate", str(ZIP_PATH)]
    vres = subprocess.run(val_cmd, cwd=str(ROOT), capture_output=True, text=True)
    print(vres.stdout)
    if vres.returncode != 0:
        print(vres.stderr, file=sys.stderr)
        sys.exit(vres.returncode)

    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        names = zf.namelist()
        assert "blender_manifest.toml" in names, f"Manifest missing from ZIP root: {names[:10]}"
        manifest_text = zf.read("blender_manifest.toml").decode("utf-8")
        assert 'version = "0.5.0"' in manifest_text
        for entry in names:
            assert "__pycache__" not in entry and not entry.endswith(".pyc"), f"Cache leaked: {entry}"
            assert not entry.lower().endswith(".blend"), f".blend leaked: {entry}"
            assert "auto_building" not in entry.lower(), f"Auto_Building entry leaked: {entry}"
    print(f"ZIP BUILD & VALIDATE PASSED: {ZIP_PATH} ({len(names)} files)")


if __name__ == "__main__":
    main()
