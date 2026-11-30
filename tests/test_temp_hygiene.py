"""A test must not leave anything in the temp directory (#62).

Each test module runs in a child process with TMPDIR pointing at a private empty directory;
whatever is left there afterwards is a leak. Because TMPDIR is inherited, leaks from scripts the
tests start are caught too.
"""
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import support  # noqa: F401  (fixtures import it from the child's PYTHONPATH)

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
CHILD_TIMEOUT = 300  # seconds; a hung module fails with its name instead of hanging the suite


def run_child(args, cwd=ROOT, pythonpath=str(TESTS)):
    """Run unittest with a private TMPDIR. Returns (returncode, tests_run, leftover entries, output)."""
    with tempfile.TemporaryDirectory() as private:
        env = dict(os.environ, TMPDIR=private)
        env.pop("PYTHONPATH", None)
        if pythonpath:
            env["PYTHONPATH"] = pythonpath
        proc = subprocess.run([sys.executable, "-m", "unittest", *args], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=CHILD_TIMEOUT)
        out = proc.stdout + proc.stderr
        ran = re.search(r"^Ran (\d+) tests?", out, re.M)
        return proc.returncode, int(ran.group(1)) if ran else 0, sorted(os.listdir(private)), out


def fixture_run(body):
    """Run a one-file fixture test module and return run_child's result."""
    with tempfile.TemporaryDirectory() as src:
        Path(src, "test_fixture.py").write_text(textwrap.dedent(body))
        return run_child(["discover", "-s", src, "-p", "test_fixture.py"])


class TempHygieneTest(unittest.TestCase):
    def test_no_test_module_leaves_temp_entries(self):
        modules = sorted(p.name for p in TESTS.glob("test_*.py") if p.name != Path(__file__).name)
        with ThreadPoolExecutor(max_workers=min(len(modules), os.cpu_count() or 4)) as pool:
            results = list(pool.map(
                lambda m: run_child(["discover", "-s", str(TESTS), "-p", m]), modules))
        for module, (code, ran, left, out) in zip(modules, results):
            with self.subTest(module=module):
                self.assertEqual(code, 0, out)
                self.assertGreater(ran, 0, f"{module} ran no tests:\n{out}")
                self.assertEqual(left, [], f"{module} left entries in the temp directory")


class InvocationTest(unittest.TestCase):
    def test_a_module_runs_by_dotted_name_from_the_repo_root(self):
        code, ran, _, out = run_child(["tests.test_config"], pythonpath="")
        self.assertEqual(code, 0, out)
        self.assertGreater(ran, 0, out)


class LeakDetectorTest(unittest.TestCase):
    def test_a_test_that_leaks_a_mkdtemp_is_reported(self):
        code, ran, left, out = fixture_run("""
            import tempfile, unittest
            class T(unittest.TestCase):
                def test_leak(self):
                    tempfile.mkdtemp()
        """)
        self.assertEqual((code, ran, len(left)), (0, 1, 1), out)

    def test_a_leak_made_by_a_subprocess_is_reported(self):
        code, ran, left, out = fixture_run("""
            import subprocess, unittest
            class T(unittest.TestCase):
                def test_leak(self):
                    subprocess.run(["mktemp", "-d"], check=True, capture_output=True)
        """)
        self.assertEqual((code, ran, len(left)), (0, 1, 1), out)

    def test_make_tmp_with_a_testcase_leaves_nothing(self):
        code, ran, left, out = fixture_run("""
            import unittest
            from support import make_tmp
            class T(unittest.TestCase):
                def setUp(self):
                    self.tmp = make_tmp(self)
                def test_it(self):
                    (self.tmp / "f").write_text("x")
        """)
        self.assertEqual((code, ran, left), (0, 1, []), out)

    def test_make_tmp_at_module_level_leaves_nothing(self):
        code, ran, left, out = fixture_run("""
            import unittest
            from support import make_tmp
            def helper():
                return make_tmp()
            class T(unittest.TestCase):
                def test_it(self):
                    (helper() / "f").write_text("x")
        """)
        self.assertEqual((code, ran, left), (0, 1, []), out)

    def test_make_tmp_removes_a_read_only_directory(self):
        code, ran, left, out = fixture_run("""
            import os, unittest
            from support import make_tmp
            class T(unittest.TestCase):
                def test_it(self):
                    d = make_tmp(self)
                    (d / "sub").mkdir()
                    (d / "sub" / "f").write_text("x")
                    os.chmod(d / "sub", 0o500)
        """)
        self.assertEqual((code, ran, left), (0, 1, []), out)

    def test_a_child_that_runs_no_tests_is_an_error(self):
        code, ran, left, out = fixture_run("this is not python\n")
        self.assertNotEqual(code, 0, out)  # the guard asserts exit 0, so it cannot pass vacuously


if __name__ == "__main__":
    unittest.main()
