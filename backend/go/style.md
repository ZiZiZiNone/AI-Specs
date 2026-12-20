# Go 代码风格与复杂度规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则与量化阈值

1. **格式与静态检查**：提交前必须 `gofmt -l .` 零输出、`go vet ./...` 零警告、推荐 `golangci-lint run` 通过。
2. **函数规模红线**：单个非测试函数建议 **≤ 50 行**、圈复杂度 **≤ 10**（`gocyclo`）、参数 **≤ 4 个**（超出封装为选项或输入结构体）。
3. **卫语句早返回（Early Return）**：先处理错误与边界条件并 `return`，保持主干逻辑左对齐，避免超过 3 层嵌套 `if`。

```go
// ✅ 正例：早返回，无多余 else
if err != nil {
    return fmt.Errorf("insert order: %w", err)
}
return toOrderResponse(ord), nil

// ❌ 反例：深层嵌套 else
if err == nil {
    if ord.ID != "" { ... }
} else { return err }
```

## 固定格式的时间文本需要核对原文

如果接口只接受一种时间拼写，例如固定为 `YYYY-MM-DDTHH:MM:SSZ`、UTC 且无小数秒，使用相应布局解析后，再用同一布局格式化并要求与原文完全一致。例如用 `layout := "2006-01-02T15:04:05Z"` 调用 `time.Parse(layout, text)`，解析无错后检查 `parsed.Format(layout) == text`。单用解析成功不等于格式合规：即使布局没写小数秒，Go 也能解析秒后的小数点或逗号加数字；只发布格式化结果会悄悄丢掉收到的小数。这里的字面 `Z` 只接受 UTC 拼写，不是用来接收任意偏移的布局。

只有合同要求唯一拼写时才做原样往返核对；允许偏移、多种拼写或小数秒精度时，分别定义允许形式，不能用单一格式化输出拒绝所有等价写法。走实际导入与写出入口覆盖有效边界、无效日期、合法零秒、小数点和逗号、不同位数及合同不接受的偏移；拒绝时保留旧结果。参见 [Go time.Parse](https://pkg.go.dev/time#Parse)。

## 检查清单

- [ ] `gofmt -l .` 与 `go vet ./...` 全部通过
- [ ] 无超 50 行函数、无超 4 参数裸签名、无深层嵌套 `else`
