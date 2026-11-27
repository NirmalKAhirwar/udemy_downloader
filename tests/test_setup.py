import importlib.util
import unittest
from pathlib import Path

SETUP_FILE = Path(__file__).resolve().parent.parent / "setup.py"
_spec = importlib.util.spec_from_file_location("project_setup", SETUP_FILE)
setup_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup_module)


class VenvPathTests(unittest.TestCase):
    def test_windows_python_path(self):
        original = setup_module.os.name
        try:
            setup_module.os.name = "nt"
            self.assertEqual(
                setup_module.venv_python(),
                setup_module.VENV_DIR / "Scripts" / "python.exe",
            )
        finally:
            setup_module.os.name = original

    def test_macos_python_path(self):
        original = setup_module.os.name
        try:
            setup_module.os.name = "posix"
            self.assertEqual(
                setup_module.venv_python(),
                setup_module.VENV_DIR / "bin" / "python",
            )
        finally:
            setup_module.os.name = original


if __name__ == "__main__":
    unittest.main()
