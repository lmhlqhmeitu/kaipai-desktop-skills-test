"""生成可离线验收的包，以及通过 WorkBuddy 托管 Node 安装的市场提交包和运行时。"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def package(binary, output, asset_base):
    here = Path(__file__).resolve().parent
    root = here.parents[1]
    assets = here / "distribution"
    manifest = json.loads((root / "skills/manifest.json").read_bytes())
    version = manifest["skill_version"]
    basename = f"kaipai-workbuddy-darwin-arm64-{version}"
    archive = basename + ".tgz"
    parsed = urlsplit(asset_base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("release_asset_base_requires_https")
    if subprocess.check_output(["/usr/bin/lipo", "-archs", binary], text=True).strip() != "arm64":
        raise ValueError("darwin_arm64_binary_required")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", binary], check=True)
    output.mkdir(parents=True, exist_ok=True)
    local_name = f"Kaipai-WorkBuddy-{version}-macOS-arm64-offline.zip"
    market_name = f"Kaipai-WorkBuddy-{version}-market.zip"
    names = (local_name, archive, market_name, "mcp.json")
    if any((output / name).exists() for name in names):
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        temp = Path(tmp)
        with ZipFile(temp / local_name, "w", ZIP_DEFLATED) as z:
            z.write(binary, "KaipaiWorkBuddy/kaipai-workbuddy")
            for name in ("安装并复制连接配置.command", "README.md"):
                z.write(assets / name, "KaipaiWorkBuddy/" + name)
        npm = {"name": "kaipai-workbuddy-darwin-arm64", "version": version, "os": ["darwin"],
               "cpu": ["arm64"], "bin": {"kaipai-workbuddy": "bin/kaipai-workbuddy"}, "private": True}
        with tarfile.open(temp / archive, "w:gz") as tar:
            desc = encoded(npm)
            info = tarfile.TarInfo("package/package.json")
            info.size = len(desc)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(desc))
            program = tarfile.TarInfo("package/bin/kaipai-workbuddy")
            program.size = binary.stat().st_size
            program.mode = 0o755
            with binary.open("rb") as stream:
                tar.addfile(program, stream)
        meta = json.loads((assets / "connector-meta.json").read_bytes())
        meta["version"] = version
        mcp = {"mcpServers": {meta["source"]: {"type": "stdio", "command": "npx",
               "args": ["--yes", "--ignore-scripts", "--package=" + asset_base.rstrip("/") + "/" + archive,
                        "kaipai-workbuddy", "--media"], "timeout": 1870000, "runtime": {"type": "node", "version": ">=18.0.0"}}}}
        (temp / "mcp.json").write_bytes(encoded(mcp))
        with ZipFile(temp / market_name, "w", ZIP_DEFLATED) as z:
            z.writestr("mcp.json", encoded(mcp))
            z.writestr("connector-meta.json", encoded(meta))
            z.write(assets / "icon.png", "icon.png")
            for item in manifest["skills"]:
                for rel, digest in item["files"].items():
                    member = Path("skills") / item["name"] / rel
                    data = (root / member).read_bytes()
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise ValueError(f"skill_manifest_mismatch: {member}")
                    z.writestr(member.as_posix(), data)
        for name in names:
            shutil.move(temp / name, output / name)
            print(name, hashlib.sha256((output / name).read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--asset-base", required=True, help="固定版本的 HTTPS 发布目录")
    args = parser.parse_args()
    package(args.binary, args.output, args.asset_base)
