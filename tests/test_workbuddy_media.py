import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "connectors/workbuddy"))
import media_jobs as jobs
from store_client import staging


@unittest.skipUnless(sys.platform == "darwin", "macOS")
class WorkBuddyMediaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enter = patch.object(jobs, "MEDIA_ROOT", self.root / "media")
        self.enter.start()
        self.addCleanup(self.enter.stop)
        self.tid = "0a1234567890bcde"
        self.inbox, self.ledger = jobs.job_paths()
        self.source = self.inbox / (self.tid + ".mov")
        self.source.write_bytes(b"\0\0\0\x18ftypqt  " + bytes(32))

    def test_snapshot_and_replay(self):
        dst = self.root / "out.mp4"
        def execute(job, name, task_id, args):
            if name == "export":
                dst.write_bytes(b"test")
                return {"ok": True, "state": "export_completed", "draft_id": "abc", "output": str(dst)}
            self.assertEqual((job / "source.mov").read_bytes(), self.source.read_bytes())
            return {"ok": True, "state": "draft_saved", "draft_id": "abc"}
        with patch.object(jobs, "handshake", return_value={"commands": ["one_click_pack"]}), \
                patch.object(jobs, "execute", side_effect=execute) as run:
            res = jobs.run_job("one_click_pack", self.tid)
            self.assertTrue(res["ok"])
            self.assertEqual(jobs.run_job("one_click_pack", self.tid), res)
            self.assertEqual(jobs.run_job("subtitle create", self.tid)["reason"], "task_id_conflict")
            dst.write_bytes(b"changed output")
            self.assertEqual(jobs.run_job("one_click_pack", self.tid)["reason"], "artifact_not_revalidated")
            dst.unlink()
            self.assertEqual(jobs.run_job("one_click_pack", self.tid)["reason"], "output_missing")
            self.assertEqual(run.call_count, 2)

    def test_incomplete_and_unsafe_input(self):
        self.assertEqual(jobs.run_job("one_click_pack", "../no")["reason"], "invalid_job_arguments")
        self.assertEqual(jobs.run_job("one_click_pack", self.tid, resume_after_unlock=True)["reason"], "task_not_found")
        job = self.ledger / self.tid
        job.mkdir()
        self.assertEqual(jobs.run_job("one_click_pack", self.tid)["reason"], "task_state_unknown")
        target = self.root / "input.mov"
        self.source.rename(target)
        self.source.symlink_to(target)
        with self.assertRaises(OSError):
            jobs.stage_video(self.inbox, job, self.tid)
        self.source.unlink()
        import os
        os.link(target, self.source)
        with self.assertRaisesRegex(jobs.native.ContractError, "staged_video_invalid"):
            jobs.stage_video(self.inbox, job, self.tid)
        self.assertFalse((job / "source.mov").exists())

    def test_staging_never_overwrites(self):
        dest = self.root / "already.mov"
        dest.write_bytes(b"unchanged")
        with self.assertRaises(FileExistsError):
            staging.snapshot(self.source, dest, delivered=False)
        self.assertEqual(dest.read_bytes(), b"unchanged")

    def test_drop_publishes_one_private_file(self):
        # 同时覆盖 APFS 快照和跨卷使用的复制路径；收件方只接受单硬链接文件。
        for mode in (0o700, 0o755):
            folder = self.root / str(mode)
            folder.mkdir()
            folder.chmod(mode)
            dest = folder / "delivered.mov"
            staging.snapshot(self.source, dest, delivered=False)
            self.assertEqual(list(folder.iterdir()), [dest])
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            self.assertEqual(dest.stat().st_nlink, 1)
            self.assertEqual(dest.read_bytes(), self.source.read_bytes())
            with self.assertRaises(FileExistsError):
                staging.snapshot(self.source, dest, delivered=False)
            self.assertEqual(list(folder.iterdir()), [dest])

    def test_existing_private_inbox_is_read_only_during_lookup(self):
        # WorkBuddy 的文件代理可能把对已有目录的 mkdir 视为冲突。
        with patch.object(Path, "mkdir", side_effect=FileExistsError(17, "File exists")):
            self.assertEqual(staging.private_directory(self.inbox), self.inbox)

    def test_host_delivery_requires_closed_file_and_ready_marker(self):
        task_id = "0b1234567890bcde"
        job = self.ledger / task_id
        job.mkdir()
        staging.deliver(self.source, self.inbox, task_id, ".mov")
        with self.assertRaisesRegex(ValueError, "input_already_staged"):
            staging.deliver(self.source, self.inbox, task_id, ".mov")
        self.assertEqual(jobs.stage_video(self.inbox, job, task_id).read_bytes(), self.source.read_bytes())
        (self.inbox / task_id / "ready").unlink()
        with self.assertRaisesRegex(jobs.native.ContractError, "staged_video_required"):
            jobs.stage_video(self.inbox, job, task_id)

    def test_resume_requires_definite_generation_lock(self):
        r = {"ok":False, "task_id":self.tid, "command":"subtitle create", "exit_code":8,
             "error":"DRAFT_BUSY", "diagnostic":{"next_action":"wait_for_release",
             "do_not_repeat_consumption":False,"side_effects_uncertain":False}}
        summary = {"ok":False, "stage":"subtitle create", "process_exit_code":8, "error":"DRAFT_BUSY"}
        f = self.root / (self.tid + ".json")
        f.write_text(json.dumps(r))
        self.assertTrue(jobs.can_resume_after_unlock(self.root, summary, "subtitle create", self.tid))
        for bad in ({"task_id":"1"*16}, {"artifact_confirmed":True}, {"quota_status":"settled"},
                    {"diagnostic":{}}, {"command":"export"}):
            f.write_text(json.dumps({**r, **bad}))
            self.assertFalse(jobs.can_resume_after_unlock(self.root, summary, "subtitle create", self.tid))
