#!/usr/bin/env python3
"""运行指定 Python 参考测试目录，零个实际执行的用例视为失败。"""
import sys
import unittest


def main() -> int:
    if len(sys.argv) != 2:
        print("用法：check-python-reference.py <测试目录>", file=sys.stderr)
        return 1
    suite = unittest.defaultTestLoader.discover(sys.argv[1])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun == len(result.skipped):
        print("Python 门禁失败：没有实际执行任何参考测试（未发现用例或用例全部跳过）。", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
