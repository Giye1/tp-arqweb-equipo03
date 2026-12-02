"""Run unittest and atomically write a JUnit report, including skipped cases."""
import os
import sys
import time
import traceback
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from redact import redact


class JUnitResult(unittest.TextTestResult):
    def __init__(self, *args):
        super().__init__(*args)
        self.suite = ET.Element("testsuite")
        self.current = None

    def startTest(self, test):
        super().startTest(test)
        classname, name = test.id().rsplit(".", 1)
        self.current = ET.SubElement(self.suite, "testcase", classname=classname, name=name)
        self.started = time.monotonic()

    def stopTest(self, test):
        self.current.set("time", f"{time.monotonic() - self.started:.6f}")
        self.current = None
        super().stopTest(test)

    def _exc_info_to_string(self, err, test):
        return redact(super()._exc_info_to_string(err, test))

    def _issue(self, test, tag, message, detail=None):
        case = self.current
        if case is None:
            case = ET.SubElement(self.suite, "testcase", classname="unittest", name=test.id())
        node = ET.SubElement(case, tag, message=redact(message))
        node.text = detail

    def _exception(self, test, tag, err):
        exc_type, exc, tb = err
        trace = traceback.TracebackException(exc_type, exc, tb, capture_locals=False)
        self._issue(test, tag, f"{exc_type.__name__}: {exc}", redact("".join(trace.format())))

    def addError(self, test, err):
        super().addError(test, err)
        self._exception(test, "error", err)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._exception(test, "failure", err)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._issue(test, "skipped", "Skipped")

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._issue(test, "skipped", "Expected failure")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._issue(test, "failure", "Unexpected success")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err:
            self._exception(test, "failure", err)


def main(args):
    if args[0] == "--clear":
        for filename in args[1:]:
            Path(filename).unlink(missing_ok=True)
        return 0
    output, mode, target = args
    path = Path(output)
    path.unlink(missing_ok=True)
    # unittest discovery normally runs with the project directory on sys.path.
    sys.path.insert(0, str(Path.cwd()))
    loader = unittest.TestLoader()
    tests = loader.discover(target) if mode == "discover" else loader.loadTestsFromName(target)
    result = unittest.TextTestRunner(verbosity=2, resultclass=JUnitResult).run(tests)
    result.suite.set("name", path.stem)
    result.suite.set("environment", os.getenv("EXAMEN_TEST_ENVIRONMENT", "local"))
    for tag, count in (("tests", len(result.suite)), ("failures", len(result.failures)),
                       ("errors", len(result.errors)), ("skipped", len(result.skipped))):
        result.suite.set(tag, str(count))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".xml.tmp")
    ET.ElementTree(result.suite).write(temporary, encoding="utf-8", xml_declaration=True)
    temporary.replace(path)
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
