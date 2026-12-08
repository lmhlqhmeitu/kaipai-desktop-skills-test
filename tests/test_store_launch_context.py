"""商店版握手必须在操作系统明确允许当前执行环境启动客户端时进行。"""

import ctypes
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


def load_helpers():
    root = Path(__file__).resolve().parents[1] / "skills"
    for path in sorted(root.glob("kaipai-*/scripts/native_cli.py")):
        spec = importlib.util.spec_from_file_location("skill_helper", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield path.parents[1].name, module


class StoreLaunchContextTest(unittest.TestCase):
    def test_launch_permission(self):
        for name, module in load_helpers():
            for policy in ([0], [1, 0]):
                with self.subTest(skill=name, policy=policy):
                    check = Mock(side_effect=policy)
                    with patch.object(ctypes, "CDLL", return_value=Mock(sandbox_check=check)):
                        module.check_app_store_launch_context()
                    self.assertEqual(check.call_count, len(policy))
                    self.assertEqual(check.call_args_list[0].args[1], None)
                    if len(policy) == 2:
                        self.assertEqual(check.call_args_list[1].args[1], b"forbidden-sandbox-reinit")

    def test_denied_and_unknown_contexts_never_start_the_client(self):
        for name, module in load_helpers():
            for policy, reason in (([1, 1], "app_store_sandbox_reinit_denied"),
                                   ([-1], "app_store_launch_context_unknown"),
                                   ([1, -1], "app_store_launch_context_unknown"),
                                   (None, "app_store_launch_context_unknown")):
                with self.subTest(skill=name, policy=policy):
                    system = Mock(sandbox_check=Mock(side_effect=policy))
                    unavailable = OSError() if policy is None else None
                    with patch.object(ctypes, "CDLL", return_value=system, side_effect=unavailable), \
                            patch.object(module.subprocess, "Popen") as launch, \
                            self.assertRaises(module.ContractError) as raised:
                        module.probe_app_store(Path("/unused"), {}, 1)
                    launch.assert_not_called()
                    self.assertEqual(raised.exception.reason, reason)
                    self.assertIs(raised.exception.details["client_started"], False)
