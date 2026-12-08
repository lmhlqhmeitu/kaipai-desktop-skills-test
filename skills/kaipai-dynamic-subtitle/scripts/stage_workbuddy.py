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
    # 从同一个 fd 读类型和数据。先在私有临时目录生成快照，然后独占发布完整文件。
    with os.fdopen(os.open(source_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        src = os.fstat(source.fileno())
        if (not stat.S_ISREG(src.st_mode) or src.st_size < 8
                or (delivered and (src.st_uid != os.getuid() or src.st_nlink != 1))):
            raise ValueError("staged_video_invalid")
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            tmp = Path(folder) / "video"
            parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                clone = ctypes.CDLL(None, use_errno=True).fclonefileat
                clone.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
                clone.restype = ctypes.c_int
                if clone(source.fileno(), parent, b"video", 0) != 0:
                    err = ctypes.get_errno()
                    if err not in (errno.EXDEV, errno.ENOTSUP):
                        raise OSError(err, "clone")
                    with tmp.open("xb") as dst:
                        shutil.copyfileobj(source, dst, 1024 * 1024)
            finally:
                os.close(parent)
            end = os.fstat(source.fileno())
            if (src.st_size, src.st_mtime_ns) != (end.st_size, end.st_mtime_ns):
                raise ValueError("staged_video_changed")
            tmp.chmod(0o600)
            os.link(tmp, target)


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
