#!/usr/bin/env python3
"""运行指定 Python 参考测试目录，至少需要一个实际通过的用例。"""
import sys
import unittest


class ReferenceResult(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity):
        super().__init__(stream, descriptions, verbosity)
        self.completed_case = False
        self.passing_subtest = False

    def startTest(self, test):
        self.passing_subtest = False
        super().startTest(test)

    def stopTest(self, test):
        self.completed_case |= self.passing_subtest
        super().stopTest(test)

    def addSuccess(self, test):
        self.completed_case = True
        super().addSuccess(test)

    def addSubTest(self, test, subtest, err):
        if err is None:
            self.passing_subtest = True
        super().addSubTest(test, subtest, err)

    def addExpectedFailure(self, test, err):
        # Earlier passing subtests of the same expected-failure case do not count.
        self.passing_subtest = False
        super().addExpectedFailure(test, err)


def main() -> int:
    if len(sys.argv) != 2:
        print("用法：check-python-reference.py <测试目录>", file=sys.stderr)
        return 1
    suite = unittest.defaultTestLoader.discover(sys.argv[1])
    result = unittest.TextTestRunner(verbosity=2, resultclass=ReferenceResult).run(suite)
    if not result.wasSuccessful():
        return 1
    if not result.completed_case:
        print("Python 门禁失败：没有实际执行并通过的参考用例（未发现用例，或只有跳过和预期失败）。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
