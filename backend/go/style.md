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

## 切片只读共享与独立副本分开

在 Go 中，从原切片取一段只是得到共享底层数组的视图。对视图内已有元素赋值会改动原数据；视图还有容量时，`append` 也可能覆盖原切片在该段后面的元素。需要独立编辑或提交时的快照，在读取原数据稳定时用 `slices.Clone(part)`（Go 1.21+）复制这段。它是浅复制；元素还含指针、切片、映射或其他可变数据时，只复制合同要求独立的内容。

如果只想防止追加写入视图后面的原元素，且允许双方继续共享已有元素，可用 `part[:len(part):len(part)]` 或 `slices.Clip(part)` 限制容量。这不是副本，也不为并发访问提供保护。通过实际输出同时核对编辑或追加后的结果和原列表；覆盖有剩余容量、无剩余容量、空视图及已有元素更新。参见 [Go append](https://go.dev/ref/spec#Appending_and_copying_slices)、[slices.Clone](https://pkg.go.dev/slices#Clone) 与 [slices.Clip](https://pkg.go.dev/slices#Clip)。

## 二分查找先判断是否命中，再取元素

已有按同一规则排序的切片、需要反复查找时，Go 1.21+ 可用 `i, found := slices.BinarySearch(keys, key)`；按业务字段比较时用 `slices.BinarySearchFunc`，比较顺序必须与切片的排序一致（包括升降序）。只有 `found` 为真才读取命中元素；没找到时 `i` 是插入位置，即使小于切片长度也不是命中。只在业务确实要维护有序集合时使用该位置来插入。

有重复键时，返回同序中的第一个匹配。若合同要求唯一、全部或由另一字段选优，分别验证唯一性或定义所需的范围与顺序，不把首个位置当成默认业务规则。数据从外部载入且顺序不受保证时，按合同在建立索引时验证或排序；对未排序数据只做一次查找通常直接扫描，不为一次查询额外排序。

通过实际查询路径检查空集合、准确命中、合法零值、夹在两键之间的未命中、范围两端、重复键及约定的排序方向；同时确认无效索引或读取失败没有被当成“没找到”。参见 [Go slices.BinarySearch](https://pkg.go.dev/slices#BinarySearch) 与 [slices.BinarySearchFunc](https://pkg.go.dev/slices#BinarySearchFunc)。

## 固定格式的时间文本需要核对原文

如果接口只接受一种时间拼写，例如固定为 `YYYY-MM-DDTHH:MM:SSZ`、UTC 且无小数秒，使用相应布局解析后，再用同一布局格式化并要求与原文完全一致。例如用 `layout := "2006-01-02T15:04:05Z"` 调用 `time.Parse(layout, text)`，解析无错后检查 `parsed.Format(layout) == text`。单用解析成功不等于格式合规：即使布局没写小数秒，Go 也能解析秒后的小数点或逗号加数字；只发布格式化结果会悄悄丢掉收到的小数。这里的字面 `Z` 只接受 UTC 拼写，不是用来接收任意偏移的布局。

只有合同要求唯一拼写时才做原样往返核对；允许偏移、多种拼写或小数秒精度时，分别定义允许形式，不能用单一格式化输出拒绝所有等价写法。走实际导入与写出入口覆盖有效边界、无效日期、合法零秒、小数点和逗号、不同位数及合同不接受的偏移；拒绝时保留旧结果。参见 [Go time.Parse](https://pkg.go.dev/time#Parse)。

## 检查清单

- [ ] `gofmt -l .` 与 `go vet ./...` 全部通过
- [ ] 无超 50 行函数、无超 4 参数裸签名、无深层嵌套 `else`
