"""Build a fixed-location macOS installer from the prepared app directory."""
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import xml.etree.ElementTree as ET


IDENTIFIER = "io.github.douyinsparkflow.desktop"
LOCATION = "/Applications"


def set_product(path: Path, name: str, version: str) -> None:
    # --synthesize 不会像 --component 那样自动保留安装窗口的标题。
    tree = ET.parse(path)
    root = tree.getroot()
    for tag in ("title", "product"):
        for old in root.findall(tag):
            root.remove(old)
    root.insert(0, ET.Element("product", id=IDENTIFIER, version=version))
    title = ET.Element("title")
    title.text = name
    root.insert(0, title)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def verify(expanded: Path, name: str) -> None:
    if ET.parse(expanded / "Distribution").findtext("title") != name:
        raise ValueError("PKG 标题缺失")
    info, = expanded.glob("*/PackageInfo")
    package = ET.parse(info).getroot()
    if package.get("install-location") != LOCATION or package.findall("./relocate/bundle"):
        raise ValueError("PKG 必须固定安装到 /Applications")


def build(work: Path, name: str, version: str, output: Path) -> None:
    # 禁止安装器跟随下载目录、旧 DMG 或构建目录里的同 ID 副本。
    component = {
        "RootRelativeBundlePath": name + ".app",
        "BundleIsRelocatable": False,
        "BundleHasStrictIdentifier": True,
        "BundleIsVersionChecked": True,
        "BundleOverwriteAction": "upgrade",
    }
    components = work / "components.plist"
    requirements = work / "requirements.plist"
    components.write_bytes(plistlib.dumps([component]))
    requirements.write_bytes(plistlib.dumps({"arch": [platform.machine()]}))

    package = work / f"{name}.pkg"
    distribution = work / "Distribution"
    subprocess.run(["pkgbuild", "--root", work / "volume", "--install-location", LOCATION,
                    "--component-plist", components, "--identifier", IDENTIFIER,
                    "--version", version, package], check=True)
    subprocess.run(["productbuild", "--synthesize", "--product", requirements,
                    "--package", package, distribution], check=True)
    set_product(distribution, name, version)
    subprocess.run(["productbuild", "--distribution", distribution, "--package-path", work,
                    output], check=True)
    expanded = work / "expanded"
    subprocess.run(["pkgutil", "--expand", output, expanded], check=True)
    verify(expanded, name)


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4]))
