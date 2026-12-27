"""directory/zapcloud matches the skill and holds nothing Claude's directory refuses: python tests/test_directory.py"""
import pathlib
import subprocess
import sys

tool = pathlib.Path(__file__).parent.parent / "tools/build_directory.py"
sys.exit(subprocess.run([sys.executable, str(tool), "--check"]).returncode)
