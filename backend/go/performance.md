# Go 性能与内存规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则与正反示例

1. **热路径预分配容量**：已知切片/Map 长度时使用 `make([]T, 0, n)` / `make(map[K]V, n)` 减少扩容拷贝；高频字符串拼接使用 `strings.Builder`。
2. **基准测试驱动**：性能优化提交须附 `go test -bench=. -benchmem` 前后对比数据，禁止无数据微优化。

```go
// ✅ 正例：预分配切片容量
items := make([]api.OrderResponse, 0, len(res.Items))
for _, ord := range res.Items {
    items = append(items, toOrderResponse(ord))
}

// ❌ 反例：热循环内用 += 反复拼接大字符串
var out string
for _, s := range parts { out += s }
```

## 批处理逐项关闭资源

如果循环里的文件或响应正文只需要在本轮使用，不要在整个批处理函数的循环体里直接 `defer Close()`：这些调用要等所在函数返回才会执行，不会在每轮结束时执行。把单项的打开、使用和关闭放在小函数内，在该函数中 `defer` 清理，或显式在每条退出路径关闭。确实要跨多项共享的资源放在外层管理；如果关闭错误会影响业务结果，也要处理它。

验收实际跑多项输入，核对处理下一项前上一项已关闭。再让中间项读取或解析失败，确认已经打开的资源均被释放，也没有误处理后续项。不要靠耗尽进程文件句柄来证明问题。参见 [Go 语言规范：defer](https://go.dev/ref/spec#Defer_statements)。

## 检查清单

- [ ] 已知容量切片已预分配，大字符串拼接使用 `strings.Builder`
- [ ] 性能优化 PR 附带 `go test -bench -benchmem` 基线对比
