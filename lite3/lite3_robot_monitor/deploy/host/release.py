"""Install immutable artifacts and switch the project symlink on the same filesystem."""

from dataclasses import dataclass
from pathlib import Path
import json
import os
import shutil
import tarfile
from tempfile import TemporaryDirectory, NamedTemporaryFile
from uuid import uuid4

from .manifest import BUILD, ROBOT, digest, executable, expect, verify

MAX_ARCHIVE = 160 * 1024 * 1024


@dataclass(frozen=True)
class Layout:
    robot: str
    prefix: Path = Path("/")

    def __post_init__(self):
        expect(ROBOT.fullmatch(self.robot), "设备 ID 无效")

    @property
    def base(self):
        return self.prefix / "opt/lite3-monitor"

    @property
    def current(self):
        return self.base / "current"

    @property
    def config(self):
        return self.prefix / "etc/lite3-monitor" / self.robot

    @property
    def backup(self):
        return self.prefix / "var/backups/lite3-monitor"

    @property
    def control(self):
        return self.prefix / "var/lib/lite3-monitor" / self.robot / "control"

    @property
    def units(self):
        return self.prefix / "etc/systemd/system"

    @property
    def motion_override(self):
        return self.units / ("lite3-control@" + self.robot + ".service.d") / "70-motion.conf"

    @property
    def motion_overrides(self):
        legacy = self.prefix / "run/systemd/system" / self.motion_override.relative_to(self.units)
        return self.motion_override, legacy

    def release(self, build):
        expect(BUILD.fullmatch(build), "非法版本号")
        return self.base / "releases" / build

    def check_robot(self, register=False):
        # The installation has one system-wide current symlink and one target.
        # Do not let a mistyped robot id switch units for another site.
        path = self.base / "robot-id"
        if register and not path.exists():
            expect(not self.current.is_symlink(), "已有未登记的活动版本")
            atomic_file(path, (self.robot + "\n").encode())
        expect(
            path.is_file() and not path.is_symlink() and path.read_text().strip() == self.robot,
            "设备 ID 和已安装实例不一致",
        )

    def active(self):
        if self.current.is_symlink():
            actual = self.current.resolve(strict=True)
            expect(actual == self.release(actual.name), "current 必须指向本项目的版本目录")
            return actual.name
        expect(not self.current.exists(), "current 被其他文件占用")
        return None


def sync_dir(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_file(path, content, mode=0o644, uid=None, gid=None):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        try:
            stream.write(content)
            stream.flush()
            if uid is not None and gid is not None:
                os.fchown(stream.fileno(), uid, gid)
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            os.replace(stream.name, path)
            sync_dir(path.parent)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def point(path, destination):
    temp = path.parent / (".link-" + uuid4().hex)
    try:
        temp.symlink_to(destination)
        os.replace(temp, path)
        sync_dir(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def unpack(archive, target):
    total = 0
    with tarfile.open(archive, "r:gz") as bundle:
        for index, entry in enumerate(bundle):
            rel = Path(entry.name)
            total += entry.size
            expect(
                index < 20000 and 0 <= entry.size <= MAX_ARCHIVE and total <= MAX_ARCHIVE,
                "归档超出版本包预算",
            )
            expect(
                entry.isfile()
                and not rel.is_absolute()
                and ".." not in rel.parts
                and rel.as_posix() == entry.name
                and rel.parts,
                "只接受相对路径的普通文件",
            )
            dst = target / rel
            dst.parent.mkdir(exist_ok=True, parents=True)
            with dst.open("xb") as output:
                with bundle.extractfile(entry) as data:
                    shutil.copyfileobj(data, output)
                os.fchmod(output.fileno(), 0o755 if executable(entry.name) else 0o644)


def install(layout, archive, sha256):
    expect(archive.is_file() and archive.stat().st_size <= MAX_ARCHIVE, "版本包不可读或过大")
    releases = layout.base / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=releases, prefix=".install-") as temp:
        frozen = Path(temp) / "incoming.tar.gz"
        shutil.copyfile(archive, frozen)
        expect(digest(frozen) == sha256, "发布包校验值不匹配")
        content = Path(temp) / "unpacked"
        content.mkdir()
        unpack(frozen, content)
        manifest = verify(content)
        build = manifest["build_id"]
        destination = layout.release(build)
        if destination.exists():
            expect(
                not destination.is_symlink() and verify(destination, build) == manifest,
                "同名版本已存在且内容不一致",
            )
            return build
        for folder in content.rglob("*"):
            if folder.is_dir():
                folder.chmod(0o755)
        content.chmod(0o755)
        content.rename(destination)
        sync_dir(releases)
    return build


def seed_lock(layout, owner=None):
    # Never touch an existing interlock even if it is unreadable. The control
    # service treats malformed and missing records as locked, including at boot.
    storage = layout.control
    record = storage / "interlock.json"
    if storage.exists():
        expect(storage.is_dir() and not storage.is_symlink(), "控制数据目录无效")
        return False
    storage.mkdir(parents=True, mode=0o700)
    uid, gid = owner or (os.getuid(), os.getgid())
    body = dict(schema=1, robot_id=layout.robot, locked=True)
    atomic_file(record, (json.dumps(body) + "\n").encode(), 0o600, uid, gid)
    if owner:
        os.chown(storage, uid, gid)
    return True
