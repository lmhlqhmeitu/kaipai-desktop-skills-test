"""两种商店版视频任务；只从宿主已交付的收件箱读媒体，不接受命令行或任意路径。"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

from store_client import native, handshake, staging, verified_client


MEDIA_ROOT = Path.home() / "Movies" / "KaipaiAgent"
TASK_ID = re.compile(r"[0-9a-f]{16}")
SELECTION = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,79}")
KINDS = {"one_click_pack": "--template", "subtitle create": "--material"}


def failure(reason, **details):
    return {"ok": False, "reason": reason, "auto_retry": False, **details}


def job_paths():
    root = staging.private_directory(MEDIA_ROOT)
    return staging.private_directory(root / "Inbox"), staging.private_directory(root / "Jobs")


def stage_video(inbox, job, task_id):
    matches = [p for ext in (".mp4", ".mov") if (p := inbox / (task_id + ext)).exists()]
    # 新版普通文件流交付以 ready 标志发布，旧版按任务号平铺的完整文件仍可读取。
    delivery = inbox / task_id
    if os.path.lexists(delivery):
        folder = delivery.lstat()
        if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o077:
            raise native.ContractError("unsafe_job_directory")
        ready = delivery / "ready"
        if not ready.is_file() or ready.is_symlink():
            raise native.ContractError("staged_video_required")
        matches.extend(p for ext in (".mp4", ".mov") if (p := delivery / ("source" + ext)).exists())
    if len(matches) != 1:
        raise native.ContractError("staged_video_required")
    video = matches[0]
    target = job / ("source" + video.suffix)
    try:
        staging.snapshot(video, target, delivered=True)
    except ValueError as error:
        raise native.ContractError(str(error)) from None
    return target


def store(path, data):
    temp = path.with_suffix(".writing")
    with temp.open("x", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False)
        output.flush()
        os.fsync(output.fileno())
    temp.replace(path)


def output_identity(path):
    file = Path(path)
    if not file.is_absolute():
        return None
    try:
        item = file.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(item.st_mode) or not item.st_size:
        return None
    return [item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns]


def status(task_id, expected=None):
    if not TASK_ID.fullmatch(task_id):
        return failure("task_id_invalid")
    if not (MEDIA_ROOT / "Jobs" / task_id).exists():
        return failure("task_not_found")
    _, jobs = job_paths()
    job = jobs / task_id
    if job.resolve() != job:
        return failure("unsafe_job_directory")
    if expected is not None:
        request = job / "request.json"
        if not request.exists():
            return failure("task_state_unknown", task_id=task_id)
        if native.read_json(request) != expected:
            return failure("task_id_conflict", task_id=task_id)
    final = job / "final.json"
    if not final.is_file():
        return failure("task_state_unknown", task_id=task_id)
    saved = native.read_json(final)
    if type(saved.get("ok")) is not bool or saved.get("task_id") != task_id:
        return failure("task_state_unknown", task_id=task_id)
    if saved["ok"]:
        output = saved.get("output")
        if not isinstance(output, str) or saved.get("state") != "export_completed":
            return failure("task_state_unknown", task_id=task_id)
        stamp = output_identity(output)
        if not stamp:
            return failure("output_missing", task_id=task_id)
        if saved.get("output_identity") != stamp:
            return failure("artifact_not_revalidated", task_id=task_id)
    return saved


def execute(job, name, task_id, args):
    path, _, _ = verified_client()
    native.check_app_store_launch_context()
    receipt = job / (task_id + ".json")
    if receipt.exists():
        receipt = job / (task_id + "-" + secrets.token_hex(8) + ".json")
    cmd = [str(path), "--cli", *name.split(), *args, "--json", "--non-interactive",
           "--task-id", task_id, "--result-file", str(receipt), "--timeout", "900"]
    process = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=930, shell=False)
    raw = native.read_json(receipt)
    summary = native.inspect_result(raw, name, task_id, process.returncode, app_store=True)
    summary["native_receipt"] = receipt.name
    return summary


def can_resume_after_unlock(job, previous, kind, task_id):
    phase = previous.get("stage")
    if (previous.get("ok") is not False or previous.get("error") != "DRAFT_BUSY"
            or phase != kind or previous.get("process_exit_code") != 8):
        return False
    filename = previous.get("native_receipt", task_id + ".json")
    if not isinstance(filename, str) or not re.fullmatch(task_id + r"(?:-[0-9a-f]{16})?\.json", filename):
        return False
    receipt = native.read_json(job / filename)
    diagnostic = receipt.get("diagnostic", {})
    return (isinstance(diagnostic, dict) and receipt.get("ok") is False and receipt.get("command") == phase
            and receipt.get("task_id") == task_id and receipt.get("error") == "DRAFT_BUSY"
            and receipt.get("exit_code") == 8 and not receipt.get("artifact_confirmed")
            and receipt.get("quota_status") in (None, "not_required")
            and diagnostic.get("side_effects_uncertain") is False
            and diagnostic.get("do_not_repeat_consumption") is False
            and diagnostic.get("next_action") == "wait_for_release")


def run_job(kind, task_id, selection="random", resume_after_unlock=False):
    if kind not in KINDS or not TASK_ID.fullmatch(task_id) or not SELECTION.fullmatch(selection):
        return failure("invalid_job_arguments")
    inbox, jobs = job_paths()
    job = jobs / task_id
    request = {"command": kind, "selection": selection}
    # 原子占用跨进程共用的任务号。终态不明和并发重放都只查询，避免二次生成或核销。
    if resume_after_unlock and not job.exists():
        return failure("task_not_found", task_id=task_id)
    is_new = True
    try:
        job.mkdir(mode=0o700)
    except FileExistsError:
        if not resume_after_unlock:
            return status(task_id, request)
        is_new = False
    if job.resolve() != job:
        return failure("unsafe_job_directory")
    export_id = hashlib.sha256(("kaipai-store-export/" + task_id).encode()).hexdigest()[:16]
    ids = {"task_id": task_id, "export_task_id": export_id}
    # 显式恢复也要互斥。只恢复原生回执明确未产生副作用的草稿占用，未知状态保留原单。
    with os.fdopen(os.open(job / ".lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "wb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return failure("task_state_unknown", **ids)
        if not is_new:
            checked = status(task_id, request)
            if not can_resume_after_unlock(job, checked, kind, task_id):
                return checked
            (job / "final.json").rename(job / ("busy-" + secrets.token_hex(8) + ".json"))
        stage = "capabilities"
        try:
            if is_new:
                store(job / "request.json", request)
            if kind not in handshake()["commands"]:
                raise native.ContractError("command_incompatible")
            stage = kind
            if is_new:
                source = stage_video(inbox, job, task_id)
            else:
                sources = [f for f in (job / "source.mov", job / "source.mp4") if f.is_file() and not f.is_symlink()]
                if len(sources) != 1:
                    raise native.ContractError("staged_video_required")
                source = sources[0]
            result = execute(job, kind, task_id, ["--input", str(source), KINDS[kind], selection])
            draft_id = result.get("draft_id") if result.get("ok") and result.get("state") == "draft_saved" else None
            if draft_id:
                stage = "export"
                result = execute(job, "export", export_id, ["--draft", draft_id, "--format", "mp4",
                                                           "--resolution", "1080"])
                result["generated_draft_id"] = draft_id
                if result.get("ok") and (result.get("state") != "export_completed" or result.get("draft_id") != draft_id):
                    result = failure("draft_receipt_mismatch")
                elif result.get("ok"):
                    stamp = output_identity(result["output"])
                    if stamp:
                        result["output_identity"] = stamp
                    else:
                        result = failure("output_missing")
        except native.ContractError as error:
            result = failure(error.reason, **error.details)
        except (OSError, subprocess.SubprocessError):
            result = failure("task_state_unknown")
        result = {**result, **ids, "stage": stage}
        store(job / "final.json", result)
        return result
