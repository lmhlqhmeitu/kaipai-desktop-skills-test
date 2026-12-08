"""校验商店客户端并核对本次原生能力握手。"""

import importlib.util
from pathlib import Path
import sys


# 使用随此版本交付的校验器；不接受宿主传入的命令、路径、环境覆盖或开发摘要。
root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
script = root / "skills/kaipai-one-click-pack/scripts/native_cli.py"
def module_at(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


native = module_at(script)
staging = module_at(script.with_name("stage_workbuddy.py"))


def verified_client():
    if sys.platform != "darwin":
        raise native.ContractError("platform_unsupported")
    path = native.native_path("/Applications/开拍.app", "darwin")
    manifest = native.load_manifest()
    version = native.macos_bundle_version(path)
    if version:
        native.check_minimum_version(version, manifest)
    identity = native.verify_publisher(path, "darwin", 45)
    if identity.get("publisher_verified") is not True or identity.get("channel") != "mac_app_store":
        raise native.ContractError("mac_app_store_client_required")
    return path, manifest, identity


def handshake():
    path, manifest, identity = verified_client()
    receipt = native.probe_app_store(path, manifest, 30)
    return {"ok": True, "command": receipt["command"], "task_id": receipt["task_id"],
            "client_version": receipt["client_version"], "client_identity": identity,
            "commands": [row["name"] for row in receipt["commands"]]}
