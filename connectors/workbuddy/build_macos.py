"""构建 macOS 测试发行件。签名身份由发布方提供；脚本不修改本机 Agent 配置。"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--codesign-identity")
args = parser.parse_args()
src = Path(__file__).resolve().parent
root = src.parents[1]
output = args.output.resolve()
output.mkdir(parents=True, exist_ok=True)
if (output / "kaipai-workbuddy").exists():
    parser.error("output exists")
with tempfile.TemporaryDirectory() as temp:
    cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--onefile", "--name", "kaipai-workbuddy",
           "--specpath", temp, "--workpath", str(Path(temp) / "work"), "--distpath", str(output),
           "--paths", str(src), "--copy-metadata", "mcp"]
    if args.codesign_identity:
        cmd += ["--codesign-identity", args.codesign_identity]
    # 只收录清单内的文件，避免将构建机的缓存和本地配置放进发行包。
    import json
    import hashlib
    manifest = root / "skills/manifest.json"
    cmd += ["--add-data", str(manifest) + ":skills"]
    for item in json.loads(manifest.read_bytes())["skills"]:
        for rel, digest in item["files"].items():
            path = Path("skills") / item["name"] / rel
            if hashlib.sha256((root / path).read_bytes()).hexdigest() != digest:
                raise ValueError(f"skill_manifest_mismatch: {path}")
            cmd += ["--add-data", str(root / path) + ":" + str(path.parent)]
    subprocess.run([*cmd, str(src / "server.py")], check=True)
