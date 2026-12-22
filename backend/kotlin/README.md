# Kotlin/JVM：协程取消与完整测试

路径基准：规范路径相对规范库根 `<SPEC_ROOT>`；命令中的业务文件相对业务 Git 根目录。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

修改 `.kt` 文件时读本页。通常沿用项目已有的 Gradle 构建及测试，不为接入规范换构建系统。缺工具、仅跑部分测试或零用例不能算通过。若沙箱拦住 Gradle 启动，说明拦截和未验证项，不降低防护，也不把其他入口当作 Gradle 验收。

## 默认做法

调用方取消协程时，结束操作，不把取消变成普通业务失败或默认值。需要在 IO 失败时降级，优先捕获预期的 `IOException`。如果统一边界必须捕获更宽的异常，先重新抛出 `CancellationException`，再处理可恢复错误。

只检查任务已标为取消不够。用信号确认任务已开始，再取消并等待结束，检查取消后没有写入、且清理只执行一次。另测正常返回和预期 IO 失败。[Kotlin 官方取消指南](https://kotlinlang.org/docs/cancellation-and-timeouts.html)

## 怎样确认

以下自动门禁仅支持明确选择独立编译的 Linux Kotlin/JVM 项目。不适用于 Gradle 构建验收、Android、Kotlin Multiplatform、混合 Java 源码、自定义 JUnit 运行器和依赖构建脚本生成源码的项目。

项目根须事先提交 `.ai-specs-kotlin.json`，内容为 `{"profile":"jvm-junit4-kotlinc"}`。工具为 Kotlin 2.2.20、Java 21、JUnit 4.13.2 和 Hamcrest 1.3；让 `kotlinc` 和 `java` 可在 PATH 找到，`AI_SPECS_KOTLIN_LIBS` 指向存放这两份原始 JAR 的绝对目录。检查会校验 JAR 内容，不联网安装。业务和测试源码只放在 `src/main/kotlin` 与 `src/test/kotlin`。

从业务 Git 根执行；替换规范绝对路径、项目目录和本轮改动的全部 Kotlin 源文件。项目位于业务根时写 `--project .`。

```sh
python3 /path/to/spec/hooks/kotlin_verify.py --root "$PWD" --project Orders Orders/src/main/kotlin/Orders.kt
```

通过条件：当前源码重新编译，完整发现并实际通过所有用例，输出 `KOTLIN-RECEIPT`。无用例、忽略用例、缺依赖或输入变化都会阻塞。本轮新加或改过的声明不能替本轮选择测试范围。
