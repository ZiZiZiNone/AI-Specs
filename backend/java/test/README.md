# Java 17+ 最小可运行参考切片（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

列表排序方向只接受 `asc`（升序）或 `desc`（降序）。空值、空串和其他值都返回参数错误 `40001`，不会改用升序。

## 运行验证命令
```bash
javac -d /tmp/ai_specs_java_out backend/java/test/OrderSliceTest.java && java -cp /tmp/ai_specs_java_out OrderSliceTest
```
