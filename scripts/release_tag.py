"""Resolve release metadata as data, without interpolating inputs into shell code.

Canonical release tag: release-v<version> (e.g. release-v3.3.2).
Only these tags participate in version comparison.

Outputs (``key=value`` lines for ``$GITHUB_OUTPUT``):
    tag          发布 tag，形如 release-v3.3.2
    version      数字版本，形如 3.3.2
    should_build 本次是否需要构建
    create       该 tag 是否尚不存在、需要创建
    is_latest    是否为当前最高 release-v* 版本（控制 Docker 的 latest）
"""
import os
import re
import subprocess
import sys
from pathlib import Path

TAG_RE = re.compile(r"^release-v(\d+(?:\.\d+)*)$")
VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")


def read_remote_tags():
    """Return all remote tag names, or [] when git cannot query the remote."""
    try:
        out = subprocess.run(
            ["git", "ls-remote", "--tags", "--refs", "origin"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    tags = []
    for line in out.splitlines():
        if "refs/tags/" in line:
            tags.append(line.rsplit("refs/tags/", 1)[1].strip())
    return tags


def version_key(tag):
    match = TAG_RE.match(tag)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def normalize_tag(raw):
    """Accept a bare version (3.3.2) or a full tag (release-v3.3.2)."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if TAG_RE.match(raw):
        return raw
    if VERSION_RE.match(raw):
        return "release-v" + raw
    raise ValueError("发布 tag 必须是 release-v<数字版本>（例如 release-v3.3.2）")


def resolve(event_name, ref_type, ref_name, input_version, version, tags):
    version = version.strip()
    release_tags = [tag for tag in tags if TAG_RE.match(tag)]
    versions = [version_key(tag) for tag in release_tags]
    max_version = max(versions) if versions else None

    def is_latest(tag):
        key = version_key(tag)
        return "true" if (max_version is None or key >= max_version) else "false"

    if event_name == "push" and ref_type == "tag":
        tag = (ref_name or "").strip()
        match = TAG_RE.match(tag)
        if not match:
            raise ValueError("推送的 tag 必须是 release-v<数字版本>（例如 release-v3.3.2）")
        return {
            "tag": tag,
            "version": match.group(1),
            "should_build": "true",
            "create": "false",
            "is_latest": is_latest(tag),
        }

    if event_name == "push":
        if not VERSION_RE.match(version):
            raise ValueError("VERSION 文件必须是数字版本（例如 3.3.2）")
        tag = "release-v" + version
        parsed = version_key(tag)
        exists = tag in tags
        is_new = not exists and (max_version is None or parsed >= max_version)
        return {
            "tag": tag,
            "version": version,
            "should_build": "true" if is_new else "false",
            "create": "true" if is_new else "false",
            "is_latest": is_latest(tag),
        }

    # workflow_dispatch / 手动触发：默认读取 VERSION，也允许覆盖版本号。
    tag = normalize_tag(input_version) or ("release-v" + version)
    match = TAG_RE.match(tag)
    if not match:
        raise ValueError("发布 tag 必须是 release-v<数字版本>（例如 release-v3.3.2）")
    exists = tag in tags
    return {
        "tag": tag,
        "version": match.group(1),
        "should_build": "true",
        "create": "false" if exists else "true",
        "is_latest": is_latest(tag),
    }


if __name__ == "__main__":
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    ref_type = os.getenv("GITHUB_REF_TYPE", "")
    ref = os.getenv("GITHUB_REF", "")
    if not ref_type and ref.startswith("refs/tags/"):
        ref_type = "tag"
    try:
        meta = resolve(
            event_name,
            ref_type,
            os.getenv("GITHUB_REF_NAME", ""),
            os.getenv("INPUT_VERSION", ""),
            Path("VERSION").read_text(encoding="utf-8"),
            read_remote_tags(),
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
    for key, value in meta.items():
        print(f"{key}={value}")
