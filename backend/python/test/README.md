# Python 最小可运行参考切片（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

零第三方依赖的 Python 3.11+ 标准库参考切片，完整演示 `BE-101` 至 `BE-107`。

示例订单的数量和分单位单价只接受正的内建 `int`，不接受布尔值、浮点数或数字字符串；这些值在写入前按参数错误拒绝。纯内存示例不设置 64 位上限。对接固定宽度数据库或较窄的接口时，应按该边界校验结果。参见 [Python 内建数值类型](https://docs.python.org/3/library/stdtypes.html#numeric-types-int-float-complex)。

列表排序方向只接受 `asc`（升序）或 `desc`（降序）。省略排序方向时才默认升序；传入空串或其他值会返回参数错误 `40001`。

页码和每页条数只接受内建 `int`。布尔值、浮点数、字符串和空值返回 `40001`；合法整数仍按示例原有规则收敛：页码至少为 1，每页条数不大于 0 时取默认 20，最多 100。

## 运行验证命令
```bash
python3 -m unittest discover -s backend/python/test/tests -v
```
