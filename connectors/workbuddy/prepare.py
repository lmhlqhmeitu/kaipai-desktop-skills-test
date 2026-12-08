"""用户主动运行离线安装时，部署当前用户的运行程序和两个技能，交由 WorkBuddy 确认连接。"""
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


def needs_connection_config(home):
    # 已配置但停用或待信任也是已有连接。配置不可读时只更新技能，避免重复引导。
    try:
        with (home / ".workbuddy/mcp.json").open("rb") as stream:
            config = json.load(stream)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    servers = config.get("mcpServers", {}) if isinstance(config, dict) else None
    return isinstance(servers, dict) and "kaipai-desktop" not in servers


def prepare(executable, skills, home, *, skills_only=False):
    base = home / "Library/Application Support/Kaipai/WorkBuddy"
    installed = home / ".workbuddy/skills"
    for directory in (base, installed):
        directory.mkdir(parents=True, exist_ok=True)
        if directory.resolve() != directory or directory.stat().st_uid != os.getuid():
            raise ValueError(f"unsafe_install_directory: {directory}")

    binary = base / "kaipai-workbuddy"
    targets = []
    manifest = json.loads((skills / "manifest.json").read_bytes())
    for item in manifest["skills"]:
        source = skills / item["name"]
        for rel, digest in item["files"].items():
            if hashlib.sha256((source / rel).read_bytes()).hexdigest() != digest:
                raise ValueError(f"skill_manifest_mismatch: {rel}")
        targets.append((source, installed / item["name"]))

    # 新文件在目标目录所在卷内准备。备份置于技能扫描目录之外，升级和失败回滚均保留旧内容。
    backup = None
    with os.fdopen(os.open(base / ".install.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb+") as lock, ExitStack() as stack:
        fcntl.flock(lock, fcntl.LOCK_EX)
        configure = not skills_only and needs_connection_config(home)
        if configure:
            targets.insert(0, (executable, binary))
        changes = []
        for source, target in targets:
            if target.is_symlink() or (target.exists() and target.is_file() != source.is_file()):
                raise ValueError(f"unexpected_install_target: {target}")
            if target.exists() and same_payload(source, target):
                continue
            parent = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target.parent)))
            staged = parent / target.name
            if source.is_dir():
                shutil.copytree(source, staged)
            else:
                shutil.copy2(source, staged)
            changes.append((staged, target))
        if changes:
            history = base / "backups"
            history.mkdir(mode=0o700, exist_ok=True)
            if history.is_symlink():
                raise ValueError("unsafe_backup_directory")
            backup = Path(tempfile.mkdtemp(dir=history))
            # 如果 skills 位于不同卷，不做非原子的跨卷搬移。
            if any(target.exists() and target.stat().st_dev != backup.stat().st_dev for _, target in changes):
                raise ValueError("backup_volume_mismatch")
            with ExitStack() as rollback:
                for staged, target in changes:
                    if target.exists():
                        old = backup / target.name
                        target.rename(old)
                        rollback.callback(old.rename, target)
                    staged.rename(target)
                    rollback.callback(target.rename, staged)
                rollback.pop_all()
            if not any(backup.iterdir()):
                backup.rmdir()
    return binary if configure else None


def same_payload(source, target):
    if target.is_symlink():
        return False
    if source.is_file():
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            return False
        with source.open("rb") as a, target.open("rb") as b:
            return hashlib.file_digest(a, "sha256").digest() == hashlib.file_digest(b, "sha256").digest()
    if not target.is_dir():
        return False
    left = {p.name for p in source.iterdir()}
    return left == {p.name for p in target.iterdir()} and all(same_payload(source / n, target / n) for n in left)
