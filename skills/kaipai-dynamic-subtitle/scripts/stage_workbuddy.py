"""在 WorkBuddy 自己的文件权限内投递用户选定的视频。目标只能是固定收件箱。"""
import argparse
import ctypes
import errno
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or path.resolve() != path):
        raise ValueError("unsafe_job_directory")
    return path


def snapshot(source_path, target, delivered):
    with os.fdopen(os.open(source_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        src = os.fstat(source.fileno())
        if (not stat.S_ISREG(src.st_mode) or src.st_size < 8
                or (delivered and (src.st_uid != os.getuid() or src.st_nlink != 1))):
            raise ValueError("staged_video_invalid")
        parent = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            name = os.fsencode(target.name)
            # APFS 在一个系统调用内完成快照并拒绝覆盖。私有目录中无需再建临时目录或硬链接。
            if not os.fstat(parent).st_mode & 0o077:
                clone = libc.fclonefileat
                clone.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
                clone.restype = ctypes.c_int
                if clone(source.fileno(), parent, name, 0) == 0:
                    os.chmod(target, 0o600, follow_symlinks=False)
                    return
                err = ctypes.get_errno()
                if err not in (errno.EXDEV, errno.ENOTSUP):
                    raise OSError(err, os.strerror(err))
            # 跨卷时在目标卷完成复制和稳定性检查，最后用 Darwin RENAME_EXCL 独占发布。
            # 成功路径只移动已写完的文件，收件箱里不会同时出现两个硬链接。
            fd, path = tempfile.mkstemp(prefix=".staging-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as dst:
                    shutil.copyfileobj(source, dst, 1024 * 1024)
                end = os.fstat(source.fileno())
                if (src.st_size, src.st_mtime_ns) != (end.st_size, end.st_mtime_ns):
                    raise ValueError("staged_video_changed")
                rename = libc.renameatx_np
                rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
                rename.restype = ctypes.c_int
                if rename(parent, os.fsencode(os.path.basename(path)), parent, name, 0x00000004) != 0:
                    err = ctypes.get_errno()
                    raise OSError(err, os.strerror(err))
            except BaseException:
                os.unlink(path)
                raise
        finally:
            os.close(parent)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--task-id", required=True)
    args = parser.parse_args()
    try:
        ext = args.input.suffix.lower()
        if (sys.platform != "darwin" or not args.input.is_absolute() or ext not in (".mov", ".mp4")
                or not re.fullmatch("[0-9a-f]{16}", args.task_id)):
            raise ValueError("invalid_job_arguments")
        base = private_directory(Path.home() / "Movies" / "KaipaiAgent")
        inbox = private_directory(base / "Inbox")
        snapshot(args.input, inbox / (args.task_id + ext), delivered=False)
        print(json.dumps({"ok": True, "task_id": args.task_id}))
        return 0
    except (OSError, ValueError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else (
            "input_already_staged" if isinstance(exc, FileExistsError) else "staging_io_failed")
        print(json.dumps({"ok": False, "reason": reason, "auto_retry": False}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
