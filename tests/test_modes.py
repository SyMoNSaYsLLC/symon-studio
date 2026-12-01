import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack

from runtime import host


class Modes(unittest.TestCase):
    def test_startup_failure_closes_project_and_restores_layout(self):
        stack = Mock()
        stack.rows.return_value = []
        stack.compose.side_effect = ["built", RuntimeError("fixture startup failure")]
        with ExitStack() as ctx:
            def fake(name, **kwargs):
                return ctx.enter_context(patch("runtime.host."+name, **kwargs))
            fake("Stack", return_value=stack)
            for name in ("prepare","state","verify","arm_guard","memory","socket.socket",
                         "display.expected_pair","display.configure","display.save","display.atomic_json",
                         "display.apply_and_verify","display.query","display.subset"):
                fake(name)
            fake("display.screens", return_value=[{"path":"AMD-fixture"}])
            fake("display.SAVE").exists.return_value = False
            fake("model_path").return_value.is_file.return_value = True
            restore = fake("display.restore")
            with self.assertRaisesRegex(RuntimeError,"fixture startup failure"):
                host.server()
            stack.stop.assert_called_once()
            restore.assert_called_once()

    def test_foreign_project_is_refused_before_mutation(self):
        stack = object.__new__(host.Stack)
        stack.docker = ["docker"]
        stack.env = {"STUDIO_OWNER":"ours"}
        with patch("runtime.host.run",side_effect=["id",'[{"Config":{"Labels":{"com.symonsaysllc.studio":"foreign"}}}]']):
            with self.assertRaisesRegex(RuntimeError,"different installation"):
                stack.rows()
