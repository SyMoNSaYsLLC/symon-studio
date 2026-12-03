from contextlib import ExitStack, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from runtime import display_session as session


class DisplaySession(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.patch("RECORD", root / "server-display.json")
        self.patch("host.STATE", root)
        self.patch("display.SAVE", root / "snapshot.json")
        self.state = self.patch("host.state", return_value={})
        self.stack.enter_context(patch("builtins.print"))
        self.patch("host.Stack", side_effect=AssertionError("display-only opened Docker"))
        self.ops = {name: self.patch("display."+name) for name in (
            "query", "expected_pair", "screens", "subset", "configure", "save", "load",
            "apply_and_verify", "restore")}
        self.ops["save"].side_effect = lambda _: session.display.atomic_json(session.display.SAVE, {"digest":"abc"})
        self.ops["restore"].side_effect = lambda: session.display.SAVE.unlink(missing_ok=True)
        self.ops["screens"].return_value = [{"vendor":"AMD", "primary":True}]

    def patch(self, name, *args, **kwargs):
        return self.stack.enter_context(patch("runtime.display_session."+name, *args, **kwargs))

    def test_apply_and_repeat_preserve_snapshot(self):
        def armed(record):
            session.display.atomic_json(session.RECORD, record | {"session":"session1","guard":{}})
        start_guard = self.patch("arm", side_effect=armed)
        session.start()
        self.patch("intact", return_value=True)
        self.patch("alive", return_value=True)
        session.start()
        self.ops["save"].assert_called_once()
        self.ops["load"].assert_called_once()
        self.ops["apply_and_verify"].assert_called_once()
        start_guard.assert_called_once()
        session.restore()
        self.ops["restore"].assert_called_once()
        self.assertFalse(session.RECORD.exists())

    def test_compose_or_unknown_snapshot_is_preserved(self):
        self.state.return_value = {"phase":"server"}
        with self.assertRaisesRegex(RuntimeError, "Compose"):
            session.start()
        self.state.return_value = {}
        self.ops["save"](None)
        with self.assertRaisesRegex(RuntimeError, "separate recovery"):
            session.start()
        self.ops["apply_and_verify"].assert_not_called()
        self.ops["restore"].assert_not_called()

    def test_guard_failure_rolls_back_before_display_change(self):
        self.patch("arm", side_effect=RuntimeError("guard unavailable"))
        with self.assertRaisesRegex(RuntimeError, "guard unavailable"):
            session.start()
        self.ops["restore"].assert_called_once()
        self.ops["apply_and_verify"].assert_not_called()

    def test_failed_amd_check_restores_only_its_snapshot(self):
        self.ops["save"](None)
        session.display.atomic_json(session.RECORD, {"session":"token","snapshot":"abc","wanted":[]})
        self.patch("host.lock", return_value=nullcontext())
        self.patch("time.sleep")
        self.patch("intact", return_value=False)
        session.guard("other")
        self.ops["restore"].assert_not_called()
        session.guard("token")
        self.ops["restore"].assert_called_once()
