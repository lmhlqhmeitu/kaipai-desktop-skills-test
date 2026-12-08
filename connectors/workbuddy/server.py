"""经 WorkBuddy 批准的本地 MCP 工具。stdio 不监听网络。"""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import prepare
from store_client import handshake, native, root
from media_jobs import failure, run_job, status


def make_server(media, allowed=None):
    server = FastMCP("Kaipai Desktop")
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    writes = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True)

    def reply(action, *args):
        try:
            result = action(*args)
        except native.ContractError as error:
            result = failure(error.reason, **error.details)
        except (OSError, ValueError):
            result = failure("local_io_failed")
        return json.dumps(result, ensure_ascii=False)

    @server.tool(annotations=readonly)
    def kaipai_capabilities() -> str:
        """查询开拍能力"""
        return reply(handshake)

    if media:
        def run(kind, task_id, selection, resume_after_unlock):
            if allowed is not None and (kind, task_id) not in allowed:
                return failure("task_not_authorized")
            return run_job(kind, task_id, selection, resume_after_unlock)

        @server.tool(annotations=writes)
        def kaipai_one_click_pack(task_id: str, selection: str = "random", resume_after_unlock: bool = False) -> str:
            """对已交付的视频执行一键成片并导出 MP4。"""
            return reply(run, "one_click_pack", task_id, selection, resume_after_unlock)

        @server.tool(annotations=writes)
        def kaipai_dynamic_subtitle(task_id: str, selection: str = "random", resume_after_unlock: bool = False) -> str:
            """对已交付的视频生成动态字幕并导出 MP4。"""
            return reply(run, "subtitle create", task_id, selection, resume_after_unlock)

        @server.tool(annotations=readonly)
        def kaipai_task_status(task_id: str) -> str:
            """查询原任务状态。"""
            if allowed is not None and all(t != task_id for _, t in allowed):
                return json.dumps(failure("task_not_authorized"))
            return reply(status, task_id)

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", action="store_true")
    parser.add_argument("--workbuddy-config", action="store_true")
    parser.add_argument("--prepare-workbuddy", action="store_true")
    parser.add_argument("--update-workbuddy-skills", action="store_true")
    parser.add_argument("--test-pack-id")
    parser.add_argument("--test-subtitle-id")
    args = parser.parse_args()
    if args.workbuddy_config or args.prepare_workbuddy or args.update_workbuddy_skills:
        binary = Path(sys.executable).resolve()
        if args.prepare_workbuddy or args.update_workbuddy_skills:
            if not getattr(sys, "frozen", False) or sys.platform != "darwin":
                parser.error("requires packaged macOS executable")
            binary = prepare(binary, root / "skills", Path.home().resolve(), skills_only=args.update_workbuddy_skills)
            if binary is None:
                sys.exit(0)
        command = str(binary)
        argv = ["--media"] if getattr(sys, "frozen", False) else ["-IB", str(Path(__file__).resolve()), "--media"]
        print(json.dumps({"mcpServers": {"kaipai-desktop": {"type": "stdio", "command": command,
                          "args": argv, "timeout": 1870000}}}, ensure_ascii=False, indent=2))
        sys.exit(0)
    permitted = None
    if args.test_pack_id or args.test_subtitle_id:
        if not (args.test_pack_id and args.test_subtitle_id):
            parser.error("both test IDs are required")
        permitted = {("one_click_pack", args.test_pack_id), ("subtitle create", args.test_subtitle_id)}
    # SDK 会重新包装 stdout.buffer；提供独立 fd，让冻结运行时在协议结束后还能刷新原 stdout。
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as pipe, redirect_stdout(pipe):
        make_server(args.media, permitted).run(transport="stdio")
