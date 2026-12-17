# Python 错误与异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则
1. **禁裸 `except:` 与空吞异常**：永远捕获精确异常类型；禁止 `except Exception: pass`；向上重抛保留因果链 `raise DomainError(...) from exc`。
2. **统一领域异常基类**：定义 `DomainError(error_code: int, message: str, context: dict)`，入口层统一映射为 `common/rules/api-contract.md` 信封（`data: None`）。

## 必须执行的校验不用 assert

外部输入、业务约束以及写入前必须满足的条件，用显式条件检查并返回错误或抛出相应异常。不要把这些校验写成 `assert`：Python 在 `-O` 模式下省略断言，也不会执行断言表达式。必须执行的操作也不要放在断言里。内部调试断言可以保留，但程序的正常错误处理不能依赖它。

从与实际交付一致的入口验证正常输入、合法边界和无效输入，确认无效输入得到失败结果且没有提交本次写入；如果部署支持优化模式，再以 `python -O` 跑同样的业务验收。参见 [Python assert 语句](https://docs.python.org/3/reference/simple_stmts.html#the-assert-statement)。
