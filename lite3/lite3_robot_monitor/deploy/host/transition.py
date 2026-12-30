"""Whole-release transitions with a durable recovery record. No live data is copied."""

from datetime import datetime, timezone
import json
import shutil
from uuid import uuid4

from .manifest import UNITS, digest, expect, verify
from .operations import LEGACY
from .provision import snapshot_config, restore_config
from .release import atomic_file, point, sync_dir


def checkpoint(path, body):
    atomic_file(path, (json.dumps(body, ensure_ascii=False, sort_keys=True) + "\n").encode(), 0o600)


def hashes(folder):
    return {
        p.relative_to(folder).as_posix(): digest(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "change.json"
    }


class Transition:
    def __init__(self, host):
        self.host = host
        self.fs = host.fs
        self.latest = self.fs.backup / ("latest-" + self.fs.robot + ".json")
        self.pending = self.fs.backup / ("pending-" + self.fs.robot + ".json")

    def _load(self, marker):
        pointer = json.loads(marker.read_text())
        folder = self.fs.backup / pointer["folder"]
        expect(folder.is_dir() and self.fs.backup.resolve() in folder.resolve().parents, "回退清单路径无效")
        info = folder / "change.json"
        expect(digest(info) == pointer["sha256"], "回退清单已改变")
        record = json.loads(info.read_text())
        expect(record["robot"] == self.fs.robot and record["hashes"] == hashes(folder), "回退副本不完整")
        return folder, record

    def _snapshot(self, old, new, prior):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
        folder = self.fs.backup / (new or "v1-recovery") / stamp
        folder.mkdir(mode=0o700, parents=True)
        snapshot_config(self.fs, folder)
        units = folder / "units"
        units.mkdir(mode=0o700)
        if old:
            release = self.fs.release(old)
            verify(release, old)
            shutil.copyfile(release / "manifest.json", folder / "manifest.json")
        for unit in UNITS if old else LEGACY if prior["v1"] else ():
            src = self.fs.units / unit
            expect(src.is_file() and not src.is_symlink(), "单元文件缺失 " + unit)
            shutil.copyfile(src, units / unit)
        record = dict(
            robot=self.fs.robot,
            previous=old,
            requested=new,
            prior=prior,
            hashes=hashes(folder),
            earlier=json.loads(self.latest.read_text()) if self.latest.exists() else None,
        )
        path = folder / "change.json"
        checkpoint(path, record)
        marker = dict(folder=folder.relative_to(self.fs.backup).as_posix(), sha256=digest(path))
        checkpoint(self.pending, marker)
        return marker

    def _clean_new(self):
        self.host.quiet_v2()
        if self.fs.current.is_symlink():
            self.fs.current.unlink()
            sync_dir(self.fs.base)
        for unit in UNITS:
            (self.fs.units / unit).unlink(missing_ok=True)
        self.host.reload()

    def _validate_previous(self, folder, record):
        """Check the saved version before disturbing the currently running one."""
        old = record["previous"]
        if old:
            release = self.fs.release(old)
            expect(digest(folder / "manifest.json") == digest(release / "manifest.json"), "上一版本已改变")
            verify(release, old)
            for unit in UNITS:
                expect(
                    digest(folder / "units" / unit) == digest(release / "units" / unit),
                    "备份单元与版本不匹配",
                )
        elif record["prior"]["v1"]:
            for unit in LEGACY:
                expect(digest(folder / "units" / unit) == digest(self.fs.units / unit), "V1 冻结单元已改变")

    def _restore(self, folder, record):
        old = record["previous"]
        prior = record["prior"]
        self._validate_previous(folder, record)
        if old:
            self.host.preflight_backup(old, folder)
            if record["requested"] is None:
                self.host.stop_recovery()
            self.host.quiet_v2()
            release = self.fs.release(old)
            restore_config(self.fs, folder)
            self.host.preflight(old)
            self.host.copy_units(folder / "units")
            point(self.fs.current, release)
            self.host.boot(old)
            return self.host.check(old, boot=True)
        self._clean_new()
        if prior["v1"]:
            self.host.start_v1()
            return {"build": "v1", "mode": "read-only"}
        return {"build": None, "mode": "stopped"}

    def recover(self):
        if not self.pending.exists():
            return None
        folder, record = self._load(self.pending)
        result = self._restore(folder, record)
        # A power loss can occur between persisting latest and clearing pending.
        # In that case the superseded recovery target must be restored as well.
        if record.get("earlier"):
            checkpoint(self.latest, record["earlier"])
        else:
            self.latest.unlink(missing_ok=True)
        self.pending.unlink()
        sync_dir(self.fs.backup)
        return result

    def activate(self, build, source=None, restore=None):
        expect(not self.pending.exists(), "上次切换未结束，先运行 recover")
        before = self.fs.active()
        if before:
            verify(self.fs.release(before), before)
        if restore:
            self.host.preflight_backup(build, restore)
        else:
            self.host.preflight(build)
        if before == build:
            return self.host.check(build, source)
        if before is None:
            expect(not any((self.fs.units / name).exists() for name in UNITS), "存在未归属的 V2 单元")
        prior = self.host.check_before(before)
        marker = self._snapshot(before, build, prior)
        try:
            self.host.quiesce(before, prior)
            if restore:
                restore_config(self.fs, restore)
                self.host.preflight(build)
            release = self.fs.release(build)
            self.host.copy_units(release / "units")
            point(self.fs.current, release)
            self.host.boot(build)
            result = self.host.check(build, source, prior["vendor"], boot=True)
        except BaseException:
            self.recover()
            raise
        checkpoint(self.latest, marker)
        self.pending.unlink()
        sync_dir(self.fs.backup)
        return result

    def rollback(self):
        expect(not self.pending.exists(), "上次切换未结束，先运行 recover")
        expect(self.latest.is_file(), "没有已验证的上一个版本")
        folder, record = self._load(self.latest)
        before = self.fs.active()
        expect(before and record["requested"] == before, "回退记录与活动版本不一致")
        self._validate_previous(folder, record)
        expect(record["previous"] or record["prior"]["v1"], "这是首次安装，尚无可回退版本")
        try:
            verify(self.fs.release(before), before)
        except (OSError, ValueError, KeyError, TypeError):
            # Never execute readiness.py or construct a new rollback target from
            # a damaged release. Retain the trusted journal until recovery passes.
            self.host.check_disabled()
            checkpoint(self.pending, json.loads(self.latest.read_text()))
            return self.recover()
        if record["previous"]:
            return self.activate(record["previous"], restore=folder)
        prior = self.host.check_before(before)
        self._snapshot(before, None, prior)
        try:
            self.host.quiesce(before, prior)
            result = self._restore(folder, record)
        except BaseException:
            self.recover()
            raise
        self.latest.unlink()
        self.pending.unlink()
        sync_dir(self.fs.backup)
        return result
