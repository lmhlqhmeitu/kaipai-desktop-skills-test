"""定位开拍原生客户端、核对协议和读取回执；不安装软件或执行媒体业务。"""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
from xml.parsers.expat import ExpatError
import re
import secrets
import selectors
import subprocess
import stat
import sys
import tempfile
import time


MANIFEST = Path(__file__).resolve().parents[1] / "references" / "compatibility.json"
LOGIN_URL = "kaipai://account/login?from=cli"
MAX_JSON_BYTES = 2 * 1024 * 1024
TASK_ID = re.compile(r"[0-9a-fA-F]{16}")
REVISION = re.compile(r"[0-9a-fA-F]{64}")


class ContractError(Exception):
    """只携带机器可读原因，不回显 SDK 输出、凭据或异常中的任意文本。"""

    def __init__(self, reason, **details):
        super().__init__(reason)
        self.reason = reason
        self.details = details


def load_manifest():
    return read_json(MANIFEST)


def decode_json(raw):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ContractError("duplicate_json_key")
            result[key] = value
        return result

    def reject_constant(value):
        raise ContractError("invalid_json_constant")

    if len(raw) > MAX_JSON_BYTES:
        raise ContractError("json_too_large")
    try:
        result = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object,
                            parse_constant=reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ContractError("invalid_json") from None
    if not isinstance(result, dict):
        raise ContractError("json_object_required")
    return result


def read_regular_bytes(path):
    try:
        path = Path(path)
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ContractError("result_unreadable")
        # POSIX 使用不跟随链接/非阻塞句柄，再按同一 fd 检查类型；FIFO 和切换链接不能卡住 Agent。
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ContractError("result_unreadable")
            return stream.read(MAX_JSON_BYTES + 1)
    except OSError:
        raise ContractError("result_unreadable") from None


def read_json(path):
    return decode_json(read_regular_bytes(path))


def version_tuple(value):
    # 正式版本不接受未验证的预发布后缀；构建标识不改变兼容区间。
    match = re.fullmatch(r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})(?:\+[\w.-]+)?", str(value))
    if not match:
        raise ContractError("client_version_invalid")
    return tuple(int(part) for part in match.groups())


def check_minimum_version(version, manifest):
    minimum = manifest["minimum_client_version"]
    if version_tuple(version) < version_tuple(minimum):
        raise ContractError("client_version_incompatible", client_version=version, minimum=minimum)


def validate_capabilities(payload, manifest, app_store=False):
    """用版本、原生命令目录和写入模式共同识别，不能仅信任 kaipai 同名入口。"""
    if (payload.get("ok") is not True or payload.get("command") != "capabilities"
            or payload.get("cli_name") != "kaipai"):
        raise ContractError("native_contract_required")
    check_minimum_version(payload.get("client_version"), manifest)
    for field in ("schema_version", "input_schema_version"):
        if type(payload.get(field)) is not int or payload[field] != manifest[field]:
            raise ContractError("schema_incompatible", field=field)
    security = payload.get("security", {})
    integrity = payload.get("runtime_integrity")
    required = manifest.get("required_security", [])
    if app_store:
        # 仅对已由系统验证为商店签名的包启用。当前进程还须以同一渠道独立确认自身身份。
        trust = integrity.get("client_trust") if isinstance(integrity, dict) else None
        if (not isinstance(trust, dict) or trust.get("ok") is not True
                or trust.get("publisher_verified") is not True or trust.get("channel") != "mac_app_store"
                or integrity.get("publisher_verified") is not True):
            details = {}
            if isinstance(trust, dict) and trust.get("error") in ("compiled_manifest_mismatch", "publisher_verification_failed",
                                                                  "publisher_policy_unconfigured", "app_sandbox_required"):
                details["client_trust_error"] = trust["error"]
            raise ContractError("native_trust_not_enforced", **details)
        embedded = ("compiled_skill_manifest", "automatic_skill_recovery")
        if (not isinstance(security, dict) or any(security.get(key) is not False for key in embedded)
                or integrity.get("manifest_matches_binary") is not False):
            raise ContractError("native_resources_incompatible")
        if security.get("native_publisher_verification") is not True or security.get("desktop_export_billing") is not True:
            raise ContractError("native_security_contract_required")
        required = [key for key in required if key not in embedded]
    elif required and (not isinstance(integrity, dict) or integrity.get("manifest_matches_binary") is not True):
        raise ContractError("native_resources_incompatible")
    if not isinstance(security, dict) or any(security.get(key) is not True for key in required):
        raise ContractError("native_security_contract_required")
    commands = payload.get("commands")
    if not isinstance(commands, list) or any(not isinstance(item, dict) for item in commands):
        raise ContractError("command_catalog_invalid")
    names = [item.get("name") for item in commands]
    if any(not isinstance(name, str) for name in names) or len(set(names)) != len(names):
        raise ContractError("command_catalog_invalid")
    catalog = dict(zip(names, commands))
    for name, mode in manifest["commands"].items():
        if app_store and name in ("skills status", "skills repair", "skills enable", "skills disable"):
            if name in catalog:
                raise ContractError("command_incompatible", command=name)
            continue
        item = catalog.get(name, {})
        if (item.get("draft_write_mode") != mode or type(item.get("input_schema_version")) is not int
                or item["input_schema_version"] != manifest["input_schema_version"]
                or not isinstance(item.get("input_schema"), dict)):
            raise ContractError("command_incompatible", command=name)
    return payload


def native_path(value, platform):
    try:
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ContractError("absolute_client_path_required")
        if path.is_dir():
            path = path / ("Contents/MacOS/Kaipai" if path.suffix.lower() == ".app" else "Kaipai.exe")
        path = path.resolve()
        expected = "kaipai.exe" if platform == "win32" else "Kaipai"
        if path.name.lower() != expected.lower() or not path.is_file():
            raise ContractError("native_executable_required")
        # npm 的 .cmd、POSIX 包装脚本和 Node 入口不会被执行，哪怕它们改成同名。
        with path.open("rb") as stream:
            magic = stream.read(4)
    except (OSError, RuntimeError, ValueError):
        raise ContractError("native_executable_unreadable") from None
    valid = (magic[:2] == b"MZ" if platform == "win32" else
             magic in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf",
                       b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
                       b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"))
    if not valid:
        raise ContractError("native_binary_required")
    return path


def verify_publisher(path, platform, timeout, development_sha256=None):
    """执行能力握手前由系统验证签名和固定发布者。未知身份不执行，验证器输出不回显。"""
    if development_sha256 is not None:
        # 本地开发只允许调用者显式提供确切二进制的完整摘要；不能从客户端自述或回执取得。
        if not REVISION.fullmatch(development_sha256):
            raise ContractError("development_digest_invalid")
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError:
            raise ContractError("native_executable_unreadable") from None
        if digest.hexdigest() != development_sha256.lower():
            raise ContractError("development_digest_mismatch")
        return {"mode": "explicit_development_digest", "publisher_verified": False}
    policy = read_json(MANIFEST.parent / "client-trust.json")
    if policy.get("schema_version") != 1:
        raise ContractError("publisher_policy_invalid")
    env = None
    app_store = False
    deadline = time.monotonic() + timeout
    if platform == "darwin":
        team = policy.get("macos_team_id")
        identifier = policy.get("macos_bundle_id")
        if team != "PK4EEXA626" or identifier != "com.meitu.action":
            raise ContractError("publisher_policy_invalid")
        bundle = path.parents[2]
        if bundle.suffix.lower() != ".app" or path != bundle / "Contents/MacOS/Kaipai":
            raise ContractError("signed_app_bundle_required")
        base = 'anchor apple generic and identifier "com.meitu.action" and '
        team_requirement = 'certificate leaf[subject.OU] = "' + team + '"'
        website = base + team_requirement + ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
        store = (base + 'entitlement["com.apple.security.app-sandbox"] exists and '
                 '(certificate leaf[field.1.2.840.113635.100.6.1.9] exists or (' + team_requirement
                 + ' and (certificate leaf[field.1.2.840.113635.100.6.1.7] exists or '
                 'certificate leaf[field.1.2.840.113635.100.6.1.4] exists)))')
        # entitlement 只选择待验证的策略。商店身份必须同时通过整包验签，沙盒值须为布尔 true。
        try:
            with tempfile.TemporaryFile() as claims:
                shown = subprocess.run(["/usr/bin/codesign", "-d", "--entitlements", ":-", str(bundle)],
                                       stdin=subprocess.DEVNULL, stdout=claims, stderr=subprocess.DEVNULL,
                                       timeout=timeout, shell=False)
                claims.seek(0)
                data = claims.read(MAX_JSON_BYTES + 1)
                if shown.returncode == 0 and 0 < len(data) <= MAX_JSON_BYTES:
                    entitlements = plistlib.loads(data)
                    app_store = isinstance(entitlements, dict) and entitlements.get("com.apple.security.app-sandbox") is True
        except (plistlib.InvalidFileException, ExpatError, ValueError, OverflowError, RecursionError):
            app_store = False
        except subprocess.TimeoutExpired:
            raise ContractError("publisher_verification_timeout") from None
        except OSError:
            raise ContractError("publisher_verifier_unavailable") from None
        command = ["/usr/bin/codesign", "--verify", "--deep", "--strict", "--all-architectures",
                   "-R=" + (store if app_store else website), str(bundle)]
    elif platform == "win32":
        pins = policy.get("windows_certificate_sha256")
        if not isinstance(pins, list) or not pins or any(not isinstance(pin, str) or not REVISION.fullmatch(pin) for pin in pins):
            raise ContractError("publisher_policy_unconfigured")
        if sys.platform != "win32":
            raise ContractError("publisher_verifier_unavailable")
        # 系统解释器使用固定脚本，候选路径仅经环境变量传值，不参与命令字符串拼接。
        import ctypes
        system_directory = ctypes.create_unicode_buffer(32768)
        if not ctypes.windll.kernel32.GetSystemDirectoryW(system_directory, len(system_directory)):
            raise ContractError("publisher_verifier_unavailable")
        powershell = str(Path(system_directory.value) / "WindowsPowerShell/v1.0/powershell.exe")
        script = ("$ErrorActionPreference='Stop'; "
                  "$s=Get-AuthenticodeSignature -LiteralPath $env:KAIPAI_TRUST_CANDIDATE; "
                  "if($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode' -or !$s.SignerCertificate){exit 1}; "
                  "$h=[Security.Cryptography.SHA256]::Create(); "
                  "$p=[BitConverter]::ToString($h.ComputeHash($s.SignerCertificate.RawData)).Replace('-','').ToLowerInvariant(); "
                  "if(($env:KAIPAI_TRUST_PINS -split ',') -notcontains $p){exit 1}; exit 0")
        command = [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                   base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
        # 签名验证不需要业务 token；只传系统运行所需环境，并限定系统模块目录。
        system_keys = {"systemroot", "windir", "userprofile", "appdata", "localappdata", "temp", "tmp", "comspec"}
        env = {key: value for key, value in os.environ.items() if key.lower() in system_keys}
        env.update(KAIPAI_TRUST_CANDIDATE=str(path), KAIPAI_TRUST_PINS=",".join(pin.lower() for pin in pins),
                   PSModulePath=str(Path(powershell).parent / "Modules"))
    else:
        raise ContractError("platform_unsupported")
    try:
        checked = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, shell=False, timeout=max(0.01, deadline - time.monotonic()), env=env)
        if app_store and checked.returncode == 3:
            # Developer ID 发行也可能设置沙盒。此时必须通过完整官网策略，并执行官网能力契约。
            app_store = False
            command[-2] = "-R=" + website
            checked = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, shell=False, timeout=max(0.01, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        raise ContractError("publisher_verification_timeout") from None
    except OSError:
        raise ContractError("publisher_verifier_unavailable") from None
    if checked.returncode != 0:
        # Seatbelt 内真假签名可能返回同一个错误。标记只供宿主发起一次只读复核，
        # 不作为可信证据，也不给出可执行的客户端入口。
        if platform == "darwin" and os.environ.get("CODEX_SANDBOX") == "seatbelt":
            raise ContractError("publisher_verification_failed", verification_context="codex_seatbelt",
                                candidate_bundle=str(bundle))
        raise ContractError("publisher_verification_failed")
    return {"mode": "publisher", "publisher_verified": True, **({"channel": "mac_app_store"} if app_store else {})}


def installed_windows_clients():
    """只读现有 NSIS 卸载键，不创建注册表项或依赖管理员权限。"""
    if sys.platform != "win32":
        return []
    import winreg
    result = []
    key_name = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ActionStudio"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key_name, 0, winreg.KEY_READ | view) as key:
                    location = winreg.QueryValueEx(key, "InstallLocation")[0]
                    if isinstance(location, str) and os.path.isabs(location):
                        result.append(Path(location) / "Kaipai.exe")
            except OSError:
                continue
    return result


def macos_bundle_version(path):
    # 此处只提前拒绝过旧版本。元数据缺失时仍须验签并检查原生握手。
    contents = path.parent.parent
    if contents.parent.suffix.lower() != ".app" or path != contents / "MacOS/Kaipai":
        return None
    try:
        raw = read_regular_bytes(contents / "Info.plist")
        if len(raw) > MAX_JSON_BYTES:
            return None
        info = plistlib.loads(raw)
        if isinstance(info, dict) and info.get("CFBundleIdentifier") == "com.meitu.action":
            version = info.get("CFBundleShortVersionString")
            if isinstance(version, str):
                version_tuple(version)
                return version
    except (ContractError, plistlib.InvalidFileException, ExpatError, ValueError, OverflowError, RecursionError):
        pass
    return None


def windows_file_version(path):
    """只读 PE 版本资源，先排除明确过旧的 GUI 客户端，避免探测将其启动。"""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL("version.dll", use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.GetFileVersionInfoW.restype = wintypes.BOOL
    api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                                  ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    api.VerQueryValueW.restype = wintypes.BOOL
    ignored = wintypes.DWORD()
    size = api.GetFileVersionInfoSizeW(str(path), ctypes.byref(ignored))
    if not size or size > MAX_JSON_BYTES:
        return None
    buffer = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(path), 0, size, buffer):
        return None
    pointer = ctypes.c_void_p()
    length = wintypes.UINT()
    if not api.VerQueryValueW(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)):
        return None
    # VS_FIXEDFILEINFO 为 13 个 DWORD；索引 2/3 为文件版本的高/低 32 位。
    if not pointer.value or length.value < ctypes.sizeof(wintypes.DWORD) * 13:
        return None
    fields = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 13)).contents
    if fields[0] != 0xFEEF04BD:
        return None
    return (fields[2] >> 16, fields[2] & 0xFFFF, fields[3] >> 16)


def discover_candidates(platform, env):
    """只查固定安装信息和 PATH 目录，不遍历磁盘或执行通用 kaipai 包装命令。"""
    script = Path(__file__).resolve()
    if platform == "win32":
        candidates = [script.parents[3] / "Kaipai.exe"] + installed_windows_clients()
    else:
        candidates = [script.parents[4] / "MacOS/Kaipai"]
        for directory in (Path("/Applications"), Path.home() / "Applications"):
            for name in ("开拍.app", "Kaipai.app"):
                candidates.append(directory / name / "Contents/MacOS/Kaipai")
    for directory in env.get("PATH", "").split(os.pathsep):
        if os.path.isabs(directory):
            candidates.append(Path(directory) / ("Kaipai.exe" if platform == "win32" else "Kaipai"))
    result = []
    seen = set()
    for path in candidates:
        try:
            key = os.path.normcase(str(path.resolve()))
            if key not in seen and path.is_file():
                seen.add(key)
                result.append(path)
        except (OSError, RuntimeError, ValueError):
            continue
    return result


def check_app_store_launch_context():
    """在当前进程内查询 macOS 策略；被禁止重复初始化时不要启动商店客户端。"""
    import ctypes

    # 只读查询可能随系统版本变化。错误和不确定结果都不能当作允许，
    # 也不能把宿主的权限状态解释成已通过原生能力握手。
    try:
        api = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
        api.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        api.restype = ctypes.c_int
        sandboxed = api(os.getpid(), None, 0)
        if sandboxed == 0:
            return
        reinit = api(os.getpid(), b"forbidden-sandbox-reinit", 0) if sandboxed == 1 else -1
    except (AttributeError, OSError):
        reinit = -1
    if reinit == 0:
        return
    reason = "app_store_sandbox_reinit_denied" if reinit == 1 else "app_store_launch_context_unknown"
    raise ContractError(reason, phase="launch_preflight", channel="mac_app_store", client_started=False)


def probe_app_store(path, manifest, timeout):
    check_app_store_launch_context()
    # 原子结果文件可能不在商店沙盒的可写范围。SDK 在 stdout 是普通文件时会写入日志，
    # 所以使用独立管道，并限定字节、时间和任务号，超限或混合输出均不接受。
    task_id = secrets.token_hex(8)
    deadline = time.monotonic() + timeout
    args = [str(path), "--cli", "capabilities", "--json", "--task-id", task_id]
    data = bytearray()
    try:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                with selectors.DefaultSelector() as events:
                    events.register(process.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not events.select(remaining):
                            raise ContractError("probe_timeout")
                        block = os.read(process.stdout.fileno(), min(65536, MAX_JSON_BYTES + 1 - len(data)))
                        if not block:
                            break
                        data.extend(block)
                        if len(data) > MAX_JSON_BYTES:
                            raise ContractError("json_too_large")
                code = process.wait(timeout=max(0, deadline - time.monotonic()))
            finally:
                if process.poll() is None:
                    process.kill()
    except subprocess.TimeoutExpired:
        raise ContractError("probe_timeout") from None
    except OSError as error:
        raise ContractError("probe_failed", errno=error.errno) from None
    if code:
        raise ContractError("probe_failed", process_exit_code=code)
    payload = decode_json(data)
    if payload.get("task_id") != task_id:
        raise ContractError("task_id_mismatch")
    return validate_capabilities(payload, manifest, app_store=True)


def probe(path, manifest, timeout, app_store=False):
    if app_store:
        return probe_app_store(path, manifest, timeout)
    # SDK 的全局初始化/退出日志可能先于日志桥污染 stdout。握手只读取原生 CLI
    # 原子交付的独立结果文件，不从日志里截取 JSON，也不持久化 SDK 原始输出。
    with tempfile.TemporaryDirectory(prefix="kp_probe_") as directory:
        result_file = Path(directory) / "result.json"
        try:
            process = subprocess.run([str(path), "--cli", "capabilities", "--result-file", str(result_file)],
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                     # Windows SDK 的相对资源路径从安装目录解析，与调用者的工作目录无关。
                                     cwd=path.parent if sys.platform == "win32" else None,
                                     shell=False, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ContractError("probe_timeout") from None
        except OSError as error:
            # 只保留系统错误号，避免将命令行、机器路径或 SDK 日志写入诊断。
            details = {"winerror": error.winerror} if getattr(error, "winerror", None) is not None else {"errno": error.errno}
            raise ContractError("probe_failed", **details) from None
        if process.returncode != 0:
            details = {"process_exit_code": process.returncode, "result_file_present": result_file.is_file()}
            if sys.platform == "win32":
                details["process_exit_hex"] = f"0x{process.returncode & 0xffffffff:08X}"
            raise ContractError("probe_failed", **details)
        return validate_capabilities(read_json(result_file), manifest)


def locate(client=None, timeout=None, env=None, platform=None, development_sha256=None):
    platform = platform or sys.platform
    if platform not in ("win32", "darwin"):
        raise ContractError("platform_unsupported")
    if development_sha256 is not None and client is None:
        raise ContractError("explicit_development_client_required")
    if timeout is None:
        timeout = 45 if platform == "darwin" else 15
    manifest = load_manifest()
    env = os.environ if env is None else env
    explicit = client if client is not None else env.get("KAIPAI_NATIVE_CLIENT") or None
    if explicit is None:
        # 随 App 注册的独立技能绑定安装它的原生程序，不依赖 PATH、bundle 名称或源码目录。
        # 路径仅是定位提示，仍必须核对二进制类型与 capabilities；App 已移动时回到正常发现。
        hint_file = MANIFEST.parent / "installed-client.json"
        if hint_file.is_file():
            hint = read_json(hint_file).get("client")
            if isinstance(hint, str) and os.path.isabs(hint) and Path(hint).is_file():
                explicit = hint
    candidates = [Path(explicit)] if explicit is not None else discover_candidates(platform, env)
    if not candidates:
        install_url = ("https://omnibus.meitu-int.com/apps/actiondesktop:pc/build?branch=release/1.1.90"
                       if platform == "win32" else "https://www.kaipai.com/desktop")
        raise ContractError("native_client_not_found", candidates=[], install_url=install_url)
    deadline = time.monotonic() + timeout
    ready = []
    rejected = []
    for candidate in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ContractError("probe_timeout")
        try:
            path = native_path(candidate, platform)
            if platform == "win32":
                file_version = windows_file_version(path)
                version = ".".join(map(str, file_version)) if file_version is not None else None
            else:
                version = macos_bundle_version(path)
            if version is not None:
                check_minimum_version(version, manifest)
            identity = verify_publisher(path, platform, max(0.01, deadline - time.monotonic()), development_sha256)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ContractError("probe_timeout")
            app_store = identity.get("channel") == "mac_app_store"
            capabilities = probe(path, manifest, min(30 if app_store else 15, remaining), app_store)
            if (identity.get("publisher_verified") is True
                    and capabilities.get("runtime_integrity", {}).get("publisher_verified") is not True):
                raise ContractError("native_trust_not_enforced")
            ready.append((path, capabilities, identity))
        except ContractError as error:
            rejection = {"client": str(candidate), "reason": error.reason}
            if error.reason == "client_version_incompatible":
                rejection.update(error.details)
            rejected.append(rejection)
            if error.reason in ("app_store_sandbox_reinit_denied", "app_store_launch_context_unknown"):
                raise
            if explicit is not None or (len(candidates) == 1 and error.details.get("verification_context") == "codex_seatbelt"):
                raise
            if len(candidates) == 1:
                # 已定位客户端时保留真实拒绝原因及版本，避免宿主误当成未安装而另找程序。
                raise ContractError(error.reason, **error.details, candidates=rejected) from None
    if not ready:
        raise ContractError("native_clients_rejected", candidates=rejected)
    if len(ready) != 1:
        raise ContractError("native_client_ambiguous", candidates=[str(item[0]) for item in ready])
    path, capabilities, identity = ready[0]
    return {"ok": True, "client_kind": manifest["client_kind"], "skill_version": manifest["skill_version"],
            "client_version": capabilities["client_version"], "schema_version": capabilities["schema_version"],
            "client_identity": identity,
            "entry": {"command": str(path), "args": ["--cli"]},
            "login_entry": None if identity.get("channel") == "mac_app_store" else {"command": str(path), "args": [LOGIN_URL]},
            "commands": [item["name"] for item in capabilities["commands"]]}


def inspect_result(payload, command, task_id, exit_code, expected_output=None, query=False, app_store=False):
    """回执和退出码共同决定结果；任何未知状态均不授权自动重试。"""
    task_id = task_id.lower()
    summary = {"ok": False, "state": "unknown", "auto_retry": False,
               "command": command, "task_id": task_id, "process_exit_code": exit_code}
    def stop(reason, state="unknown"):
        return dict(summary, reason=reason, state=state)

    if payload.get("command") != command or type(payload.get("ok")) is not bool:
        return stop("result_contract_mismatch")
    if ("task_id" in payload or app_store) and payload.get("task_id") != task_id:
        return stop("task_id_mismatch")
    diagnostic = payload.get("diagnostic")
    if isinstance(diagnostic, dict) and diagnostic.get("schema_version") == 1:
        # 恢复建议只是数据，不自动执行回执中的命令、脚本或路径。
        allowed_actions = {"none", "inspect_task", "login_same_client", "wait_for_release", "resolve_entitlement", "check_inputs"}
        if diagnostic.get("next_action") in allowed_actions:
            summary["diagnostic"] = {key: diagnostic[key] for key in ("schema_version", "category", "phase", "next_action",
                "retry_after_recovery", "preserve_task_id", "do_not_repeat_consumption", "sdk_error_code", "sdk_error_subcode",
                "reason", "started_with_hardware", "fell_back_to_software", "used_software_encode", "workspace_free_bytes",
                "fallback_error_code", "fallback_error_subcode", "service_error_code", "process_id")
                if key in diagnostic and isinstance(diagnostic[key], (str, bool, int))}
            stage = diagnostic.get("pack_failure_stage")
            if stage in ("prepare", "task_create", "task_poll", "formula_parse", "download", "apply"):
                summary["diagnostic"]["pack_failure_stage"] = stage
                if type(diagnostic.get("pack_error_code")) is int:
                    summary["diagnostic"]["pack_error_code"] = diagnostic["pack_error_code"]
    for key in ("task_status", "quota_status", "error", "draft_id", "draft_revision", "output"):
        if isinstance(payload.get(key), str):
            summary[key] = payload[key]
    # 只说明原生客户端可显示的固定窗口，不执行回执参数，也不据此重试核销。
    if (command == "export" and not payload["ok"] and payload.get("task_id") == task_id
            and not payload.get("dry_run") and payload.get("result_delivery_ok") is not False
            and payload.get("quota_status") != "settled" and payload.get("artifact_confirmed") is not True
            and payload.get("task_status") != "completed"
            and payload.get("exit_code") == exit_code):
        dialog = payload.get("entitlement_dialog_argument")
        allowed = {"VIP_REQUIRED": (3, (LOGIN_URL, "--export-dialog=svip", "--export-dialog=max")),
                   "INSUFFICIENT_BEANS": (3, (LOGIN_URL, "--export-dialog=meidou")),
                   "NOT_LOGGED_IN": (2, (LOGIN_URL,))}
        expected = allowed.get(payload.get("error")) if isinstance(payload.get("error"), str) else None
        if expected and expected[0] == exit_code:
            if dialog in expected[1]:
                summary["entitlement_dialog_argument"] = dialog
            # 旧版官网回执用固定登录动作表达前置条件。商店版仅返回状态，不触发窗口。
            if payload.get("login_required") is True or dialog == LOGIN_URL:
                summary["login_required"] = True
    if (command == "one_click_pack" and not payload["ok"] and payload.get("task_id") == task_id
            and payload.get("error") == "NOT_LOGGED_IN" and payload.get("exit_code") == exit_code == 2
            and payload.get("login_required") is True and payload.get("reason") == "template_trial_exhausted"
            and payload.get("result_delivery_ok") is not False):
        summary["login_required"] = True
    if (payload.get("task_status") not in (None, "completed")
            or payload.get("quota_status") in ("unknown", "pending")
            or payload.get("source_changed") is True or payload.get("artifact_validation_failed") is True):
        return stop("task_state_unknown")
    if payload.get("result_delivery_ok") is False or ("exit_code" in payload and payload["exit_code"] != exit_code):
        return stop("result_delivery_failed")
    if not payload["ok"]:
        if exit_code == 0:
            return stop("exit_code_mismatch")
        error = payload.get("error")
        known_exits = {"INVALID_ARGS": 1, "NOT_LOGGED_IN": 2, "INSUFFICIENT_BEANS": 3,
                       "VIP_REQUIRED": 3, "CLOUD_FAILED": 4, "INVALID_INPUT": 5,
                       "TIMEOUT": 6, "CANCELLED": 7, "DRAFT_BUSY": 8, "TASK_BUSY": 9, "INTERNAL": 10}
        if not isinstance(error, str) or error not in known_exits or known_exits[error] != exit_code:
            return stop("error_contract_mismatch")
        # 业务入口在发布者/资源校验失败时统一返回 INTERNAL；仅采纳原生实现的固定原因。
        trust = payload.get("client_trust")
        if error == "INTERNAL" and isinstance(trust, dict) and trust.get("ok") is False:
            reason = trust.get("error")
            if reason in ("publisher_verification_failed", "publisher_policy_unconfigured",
                          "publisher_verifier_unavailable", "publisher_verification_timeout",
                          "compiled_manifest_mismatch", "packaged_skill_integrity_failed",
                          "signed_app_bundle_required", "client_path_invalid"):
                return stop(reason, "blocked")
        if error == "NOT_LOGGED_IN":
            if (payload.get("dry_run") is True or payload.get("quota_status") == "settled"
                    or payload.get("artifact_confirmed") is True or payload.get("task_status") == "completed"
                    or payload.get("interactive_required") is False):
                return stop(error, "blocked")
            recovery = summary.get("diagnostic", {})
            if command == "export" and (summary.get("entitlement_dialog_argument") != LOGIN_URL
                    or recovery.get("next_action") != "login_same_client"
                    or recovery.get("retry_after_recovery") is not True
                    or recovery.get("do_not_repeat_consumption") is True):
                return stop(error, "blocked")
            if payload.get("login_scheme_url") != LOGIN_URL:
                return stop("login_url_mismatch")
            return dict(stop("NOT_LOGGED_IN", "login_required"), login_scheme_url=LOGIN_URL)
        if error in ("DRAFT_BUSY", "TASK_BUSY", "INSUFFICIENT_BEANS", "VIP_REQUIRED"):
            return stop(error, "blocked")
        if error in ("TIMEOUT", "INTERNAL"):
            return stop(error)
        return stop(error, "failed")
    if exit_code != 0 or payload.get("business_exit_code", 0) != 0:
        return stop("exit_code_mismatch")
    if "dry_run" in payload and type(payload["dry_run"]) is not bool:
        return stop("dry_run_invalid")
    if command == "capabilities":
        try:
            validate_capabilities(payload, load_manifest(), app_store)
        except ContractError as error:
            failure = stop(error.reason)
            if error.reason in ("client_version_incompatible", "native_trust_not_enforced"):
                failure.update(error.details)
            return failure
        if payload.get("dry_run") or payload["runtime_integrity"].get("publisher_verified") is not True:
            return stop("native_trust_not_enforced")
        return dict(summary, ok=True, state="query_completed")
    if command == "draft list":
        items = payload.get("items")
        match = payload.get("match")
        if (payload.get("task_id") != task_id or not isinstance(items, list)
                or type(payload.get("count")) is not int or payload["count"] != len(items)
                or match not in ("none", "exact", "ambiguous", "partial", "recent")):
            return stop("draft_catalog_invalid")
        for item in items:
            if (not isinstance(item, dict)
                    or not all(isinstance(item.get(key), str) and item[key] for key in ("draft_id", "name", "updated_at"))
                    or type(item.get("duration_ms")) is not int or item["duration_ms"] < 0):
                return stop("draft_catalog_invalid")
        if (len({item["draft_id"] for item in items}) != len(items)
                or (match == "exact" and len(items) != 1) or (match == "none" and items)
                or (match == "ambiguous" and len(items) < 2) or (match == "partial" and not items)):
            return stop("draft_catalog_invalid")
        return dict(summary, ok=True, state="query_completed", match=match, items=items)
    if payload.get("dry_run") is True:
        return dict(summary, ok=True, state="validated")
    if command == "diagnose":
        snapshot = payload.get("task_snapshot")
        if not isinstance(snapshot, dict) or snapshot.get("task_id") != task_id or snapshot.get("artifact_revalidated") is not False:
            return stop("diagnostic_contract_mismatch")
        if "bundle" in payload:
            bundle = payload["bundle"]
            if not isinstance(bundle, dict) or bundle.get("task_id") != task_id or not isinstance(bundle.get("path"), str):
                return stop("diagnostic_bundle_invalid")
            path = Path(bundle["path"])
            files = bundle.get("files")
            allowed = {"manifest.json", "diagnostic.json", "result-summary.json", "log-events.json", "session-tail.log"}
            if (not isinstance(files, list) or not all(isinstance(f, str) and f in allowed for f in files)
                    or len(files) != len(set(files)) or not {"manifest.json", "diagnostic.json"}.issubset(files)
                    or bundle.get("log_status") not in ("not_matched", "task_matched", "user_selected")
                    or bundle.get("raw_log_included") is not ("session-tail.log" in files)
                    or type(bundle.get("log_truncated")) is not bool
                    or not path.is_absolute() or path.name != f"kaipai-{task_id}.zip"
                    or not path.parent.name.startswith("kaipai-support-")):
                return stop("diagnostic_bundle_invalid")
            try:
                if path.parent.is_symlink() or path.is_symlink() or not path.is_file() or not path.stat().st_size:
                    return stop("diagnostic_bundle_invalid")
            except (OSError, RuntimeError, ValueError):
                return stop("diagnostic_bundle_invalid")
            summary["bundle"] = {key: bundle[key] for key in ("path", "files", "log_status", "raw_log_included", "log_truncated")}
        return dict(summary, ok=True, state="query_completed", task_snapshot=snapshot)
    if command.startswith("skills "):
        registration = payload.get("skill_registration")
        if not isinstance(registration, dict) or type(registration.get("enabled")) is not bool:
            return stop("skill_status_invalid")
        return dict(summary, ok=True, state="query_completed", skill_registration=registration)
    if command == "subtitle list" or (command == "one_click_pack" and query):
        items = payload.get("items")
        if not isinstance(items, list) or type(payload.get("count")) is not int or payload["count"] != len(items):
            return stop("catalog_invalid")
        return dict(summary, ok=True, state="query_completed", count=len(items))
    if (payload.get("task_id") != task_id or payload.get("task_status") != "completed"
            or not isinstance(payload.get("draft_id"), str) or not payload["draft_id"]
            or not REVISION.fullmatch(str(payload.get("draft_revision", "")))):
        return stop("draft_receipt_incomplete")
    if command in ("subtitle apply", "subtitle create", "one_click_pack"):
        if command in ("subtitle apply", "subtitle create") and payload.get("draft_saved") is not True:
            return stop("draft_not_saved")
        # 仅成功保存后向用户交付草稿箱显示名；旧回执可以没有名称。
        if isinstance(payload.get("name"), str) and payload["name"].strip():
            summary["name"] = payload["name"]
        return dict(summary, ok=True, state="draft_saved")
    output = payload.get("output")
    if command != "export" or not isinstance(output, str) or not Path(output).is_absolute():
        return stop("output_invalid")
    if payload.get("artifact_confirmed") is not True or payload.get("quota_status") not in ("settled", "not_required"):
        return stop("artifact_not_confirmed")
    try:
        if expected_output is not None:
            if not Path(expected_output).is_absolute():
                return stop("absolute_output_path_required")
            if Path(output).resolve() != Path(expected_output).resolve():
                return stop("output_mismatch")
        if not Path(output).is_file() or Path(output).stat().st_size <= 0:
            return stop("output_missing")
    except (OSError, RuntimeError, ValueError):
        return stop("output_unreadable")
    return dict(summary, ok=True, state="export_completed", media_validation="existence_only")


def main(argv=None):
    parser = argparse.ArgumentParser()
    modes = parser.add_subparsers(dest="mode", required=True)
    locator = modes.add_parser("locate")
    locator.add_argument("--client")
    locator.add_argument("--development-client-sha256")
    locator.add_argument("--timeout", type=float)
    reader = modes.add_parser("result")
    reader.add_argument("--file", required=True)
    reader.add_argument("--stdout-file")
    reader.add_argument("--client")
    # 名称查询为可选能力，旧客户端仍可用已知 ID 编辑和导出。
    reader.add_argument("--command", choices=[*load_manifest()["commands"], "draft list", "subtitle create"], required=True)
    reader.add_argument("--task-id", required=True)
    reader.add_argument("--exit-code", type=int, required=True)
    reader.add_argument("--expected-output")
    reader.add_argument("--query", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.mode == "locate":
            if args.timeout is not None and not 0 < args.timeout <= 60:
                raise ContractError("timeout_invalid")
            result = locate(args.client, args.timeout, development_sha256=args.development_client_sha256)
        else:
            if not TASK_ID.fullmatch(args.task_id) or not Path(args.file).is_absolute():
                raise ContractError("result_arguments_invalid")
            try:
                payload = read_json(args.file)
                source = "result_file"
            except ContractError:
                if not args.stdout_file or not Path(args.stdout_file).is_absolute():
                    raise
                # 仅接受完整单个 JSON；禁止从混合 SDK 日志中猜测或截取成功回包。
                payload = read_json(args.stdout_file)
                source = "stdout_file"
            app_store = False
            if args.client:
                if args.command != "capabilities" or sys.platform != "darwin":
                    raise ContractError("result_arguments_invalid")
                identity = verify_publisher(native_path(args.client, sys.platform), sys.platform, 45)
                app_store = identity.get("channel") == "mac_app_store"
            result = inspect_result(payload, args.command, args.task_id, args.exit_code,
                                    args.expected_output, args.query, app_store)
            result["result_source"] = source
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0 if result["ok"] else 1
    except ContractError as error:
        print(json.dumps({"ok": False, "error": "INVALID_INPUT", "reason": error.reason,
                          "auto_retry": False, **error.details}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
