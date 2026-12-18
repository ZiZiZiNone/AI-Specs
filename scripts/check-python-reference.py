#!/usr/bin/env python3
"""运行指定 Python 参考测试目录，零个实际执行的用例视为失败。"""
import sys
import unittest


class ReferenceResult(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity):
        super().__init__(stream, descriptions, verbosity)
        self.completed_case = False

    def addSuccess(self, test):
        self.completed_case = True
        super().addSuccess(test)

    def addSubTest(self, test, subtest, err):
        if err is None:
            self.completed_case = True
        super().addSubTest(test, subtest, err)


def main() -> int:
    if len(sys.argv) != 2:
        print("用法：check-python-reference.py <测试目录>", file=sys.stderr)
        return 1
    suite = unittest.defaultTestLoader.discover(sys.argv[1])
    result = unittest.TextTestRunner(verbosity=2, resultclass=ReferenceResult).run(suite)
    if not result.wasSuccessful():
        return 1
    if not result.completed_case and not result.expectedFailures:
        print("Python 门禁失败：没有实际执行任何参考测试（未发现用例或用例全部跳过）。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
