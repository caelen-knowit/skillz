"""Shared helpers for the tests.

make_tmp exists because a bare tempfile.mkdtemp() is never removed: one run of the suite once
left 183 directories behind and filled the temp filesystem (#62).
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path


def _force_remove(func, path, _exc):
    """rmtree error handler: a test may have chmod'ed something read-only; make it writable and retry."""
    os.chmod(os.path.dirname(path), 0o700)
    os.chmod(path, 0o700)
    func(path)


def make_tmp(case=None):
    """Create a temp directory that is removed afterwards.

    With a TestCase, it goes when that test ends. Without one (module-level helpers), it goes
    when the module's tests have finished.
    """
    path = tempfile.mkdtemp()
    remove = lambda: shutil.rmtree(path, onerror=_force_remove)  # noqa: E731
    if case is not None:
        case.addCleanup(remove)
    else:
        unittest.addModuleCleanup(remove)
    return Path(path)
