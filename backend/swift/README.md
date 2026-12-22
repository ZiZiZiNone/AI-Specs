# Swift：结构化取消和 SwiftPM 验收

路径基准：规范路径相对规范库根 `<SPEC_ROOT>`；命令中的业务路径相对业务 Git 根目录。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

按需阅读：修改 `.swift` 源文件时读取。单改 `Package.swift`、Apple 项目配置或 Xcode 工程文件不在本自动验收范围内。

## 默认做法

子任务的结果只服务于本次操作时，用 `async let` 或任务组，使子任务随父任务取消。取消只是信号，任务要在适当处检查并及时结束；不能假设发出取消信号就阻止了之后的写入。只有任务确实需要独立生命周期，才创建 `Task {}` 并保存任务句柄，由拥有者明确取消和收尾。它不会仅因创建它的任务取消就自动停止。

可重复验收：让工作暂停，确认子任务开始，再取消父任务，放开等待点，最后检查子任务是否看到了取消。另测正常完成，避免把「始终取消」当成修复。[Swift 并发指南](https://docs.swift.org/latest/documentation/the-swift-programming-language/concurrency/)

## 怎样确认

本验收只覆盖 Linux Git 工作区、Swift 6.4.4、无外部依赖的 SwiftPM 库和常规 Swift Testing 用例。它不替代 XCTest、Xcode、iOS 或 macOS 项目的验证。每个测试模块都要实际运行；变更的库必须由已运行的测试模块直接依赖。

该命令在 6.4.4 固定使用 `--build-system native`：在 Ubuntu 22.04 的 Codex 标准沙箱里，新默认构建系统在创建本地套接字时卡住；旧构建系统可以运行，不需要关闭沙箱。这是 [SwiftPM 6.4 官方列出的兼容选项](https://docs.swift.org/latest/documentation/packagemanagerdocs/6.4/)，已标记为弃用，不建议作为其他环境的默认选项。升级 Swift 时必须重新验证默认构建系统，不能沿用此版本的通过结果。

在业务 Git 根执行。替换规范目录和包目录，列出本轮命中的全部 Swift 文件；包在业务根时用 `--project .`。

```sh
python3 /path/to/spec/hooks/swift_verify.py --root "$PWD" --project Ownership Ownership/Sources/Ownership/Ownership.swift
```

门禁从当前源码新建构建目录；比较发现的用例和实际执行结果。过期结果、筛选、零用例、跳过、已知问题、缺工具或项目范围不符都不能通过。
