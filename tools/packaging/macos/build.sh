#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
[[ $(uname -s) == Darwin ]] || { echo "请在 macOS 上构建" >&2; exit 1; }
name=DouyinSparkFlow
version=${SPARK_VERSION:-$(tr -d '[:space:]' < tools/packaging/macos/VERSION)}
[[ $version =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || { echo "无效版本号 $version" >&2; exit 1; }
case "$(uname -m)" in
  arm64)
    arch=arm64; goarch=arm64
    browser_sha=505582aa1bd3971c577f70e0cbbe016431702bdb693529abfd943b5bd9120c1c
    gost_sha=f170226106844b50ab3435147f35d4300da773efca256b50cb2f8c7d3a151101 ;;
  x86_64)
    arch=x64; goarch=amd64
    browser_sha=a0a061b1945db55b3bbe95986a82b67803311c0fedabb3946e7ab0172273daac
    gost_sha=9be5b30354bbe59b6b160af01c66b209c93335db29b272b67bd73feca4abe4ec ;;
  *) echo "未知架构" >&2; exit 1 ;;
esac
[[ $(python -c 'import platform; print(platform.machine())') == "$(uname -m)" ]]
(cd app/web/ui && npm ci && npm run build && npm run build:web -- --outDir ../web-dist)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fetch() {
  mkdir "$tmp/$1"
  curl --fail --location --retry 3 -o "$tmp/$1.tar.gz" "$2"
  echo "$3  $tmp/$1.tar.gz" | shasum -a 256 -c -
  tar -xzf "$tmp/$1.tar.gz" -C "$tmp/$1"
}
browser="cloakbrowser-darwin-$arch"
fetch cb "https://github.com/CloakHQ/CloakBrowser/releases/download/chromium-v145.0.7632.109.2/$browser.tar.gz" "$browser_sha"
fetch gost "https://github.com/go-gost/gost/releases/download/v3.3.0/gost_3.3.0_darwin_$goarch.tar.gz" "$gost_sha"
chromium=$(find "$tmp/cb" -type d -name Chromium.app -print | sed -n '1p')
gost=$(find "$tmp/gost" -type f -name gost -print | sed -n '1p')
test -x "$chromium/Contents/MacOS/Chromium"
test -f "$gost"
python -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name "$name" --icon "$PWD/app/logo.png" --osx-bundle-identifier io.github.douyinsparkflow.desktop \
  --workpath "$tmp/work" --specpath "$tmp" --distpath "$tmp/out" \
  --collect-all playwright --collect-all cloakbrowser --collect-all dotenv \
  --hidden-import geoip2.database --hidden-import maxminddb --hidden-import socksio \
  --hidden-import core.emoji --hidden-import core.template_model \
  --add-data "$PWD/app/web/web-dist:web-console" --add-data "$PWD/app/web/login.html:web-console" \
  --add-data "$PWD/app/web/dist:app/web/dist" --add-data "$PWD/core/emoji:core/emoji" "$PWD/main.py"
bundle="$tmp/out/$name.app"
bin="$bundle/Contents/MacOS"
plist="$bundle/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$version" "$plist"
plutil -replace CFBundleVersion -string "$version" "$plist"
plutil -lint "$plist"
for exe in "$bin/$name" "$chromium/Contents/MacOS/Chromium" "$gost"; do
  lipo "$exe" -verify_arch "$(uname -m)"
done
mkdir -p "$bundle/Contents/Helpers"
ditto "$chromium" "$bundle/Contents/Helpers/Chromium.app"
install -m 755 "$gost" "$bin/gost"
codesign --force --sign - "$bin/gost"
codesign --verify "$bundle/Contents/Helpers/Chromium.app"
codesign --force --sign - "$bundle"
codesign --verify "$bundle"
"$bin/gost" -V
export APP_DATA_DIR="$tmp/测试 Data" APP_SCHEDULE_AUTOREGISTER=0
"$bin/$name" scheduler status
APP_SELFTEST_SECONDS=3 "$bin/$name" app
# DMG 用于拖放，PKG 用于安装器，ZIP 保留便携分发方式。
mkdir -p dist "$tmp/volume"
base="$name-macos-$arch"
ditto -c -k --keepParent "$bundle" "$tmp/$base.zip"
unzip -tq "$tmp/$base.zip"
ditto "$bundle" "$tmp/volume/$name.app"
# 安装器不能追踪下载目录、旧 DMG 或构建目录里的同 ID 副本。
# 在创建 DMG 快捷方式前打包，安装根目录里只放应用本身。
python - "$tmp" "$name" <<'PY'
import platform, plistlib, sys
from pathlib import Path

work, name = Path(sys.argv[1]), sys.argv[2]
component = {
    "RootRelativeBundlePath": name + ".app",
    "BundleIsRelocatable": False,
    "BundleHasStrictIdentifier": True,
    "BundleIsVersionChecked": True,
    "BundleOverwriteAction": "upgrade",
}
(work / "components.plist").write_bytes(plistlib.dumps([component]))
(work / "requirements.plist").write_bytes(plistlib.dumps({"arch": [platform.machine()]}))
PY
pkgbuild --root "$tmp/volume" --install-location /Applications \
  --component-plist "$tmp/components.plist" --identifier io.github.douyinsparkflow.desktop \
  --version "$version" "$tmp/$name.pkg"
productbuild --synthesize --product "$tmp/requirements.plist" \
  --package "$tmp/$name.pkg" "$tmp/Distribution"
productbuild --distribution "$tmp/Distribution" --package-path "$tmp" "$tmp/$base.pkg"
pkgutil --expand "$tmp/$base.pkg" "$tmp/expanded"
test -s "$tmp/expanded/Distribution"
python - "$tmp/expanded" <<'PY'
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

info, = Path(sys.argv[1]).glob("*/PackageInfo")
package = ET.parse(info).getroot()
if package.get("install-location") != "/Applications" or package.findall("./relocate/bundle"):
    raise SystemExit("PKG 必须固定安装到 /Applications")
PY
ln -s /Applications "$tmp/volume/Applications"
hdiutil create -quiet -volname "$name $version" -srcfolder "$tmp/volume" \
  -format UDZO -fs HFS+ "$tmp/$base.dmg"
hdiutil verify "$tmp/$base.dmg"
(cd "$tmp" && shasum -a 256 "$base.zip" "$base.dmg" "$base.pkg" > "$base.sha256")
for suffix in zip dmg pkg sha256; do
  mv "$tmp/$base.$suffix" dist/
done
if [[ -e "dist/$name.app" ]]; then
  mv "dist/$name.app" "dist/$name-previous-$(date +%Y%m%d%H%M%S).app"
fi
ditto "$bundle" "dist/$name.app"
echo "已在 dist 生成 $name.app、$base.dmg、$base.pkg、$base.zip 和校验文件"
