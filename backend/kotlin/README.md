# Kotlin/JVM：协程取消与完整测试

路径基准：规范路径相对规范库根 `<SPEC_ROOT>`；命令中的变更文件相对业务 Git 根目录。

修改 `.kt` 时读本页。绑定离变更最近的 `build.gradle.kts`。没有可确认的 Kotlin/JVM 项目时不能用 Java 或无关项目通过来代替。

## 默认做法

当协程遇到调用方取消时，结束本次操作，不把取消转换成普通业务失败或默认值。需要在 IO 失败时降级，优先只捕获预期的 `IOException`。如果必须在统一边界捕获更宽的异常，先重新抛出 `CancellationException`，再处理可恢复错误。只检查任务已经标为取消不够：用同步信号确认任务已开始，再取消并等待结束，验证取消后的状态没有写入，且清理只执行一次。

[官方取消语义](https://kotlinlang.org/docs/cancellation-and-timeouts.html)

## 怎样确认

自动验收只覆盖受信任的 Linux Git 项目、单模块 Kotlin/JVM Gradle 构建及未筛选的 JUnit 4 `test` 任务。使用与项目匹配的 Gradle 和已准备的依赖缓存；验收本身离线，不下载依赖。Android、Kotlin Multiplatform、自定义测试任务或运行器不在此范围内，应按项目入口另行验证，不把手工验收算作本自动门禁通过。

在业务 Git 根运行。将 `/path/to/spec` 替换成规范库绝对路径，`Orders` 和源码替换成实际项目及本轮命中的全部 Kotlin 文件；项目在根目录时用 `--project .`。

```sh
python3 /path/to/spec/hooks/kotlin_verify.py --root "$PWD" --project Orders Orders/src/main/kotlin/Orders.kt
```

命令须从当前源码重新构建，验证变更文件归入主或测试源码集，并实际执行完整测试。成功输出 `KOTLIN-RECEIPT`。缺工具、缺依赖、零用例、筛选、跳过、过期结果或业务断言失败都不算通过。
