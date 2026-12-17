# C# / .NET 规则

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

- 业务逻辑保持可独立测试，不依赖启动 HTTP 服务或连接真实数据库。涉及基础设施时，再按生效的入口补集成验收。
- 核对改动文件确实由目标项目编译，且测试项目确实引用该项目。不能用其他项目通过、未执行用例、过滤用例或旧编译产物证明当前改动通过。

## 怎样验证

- 此门禁仅接受已获授权的、单目标 `net10.0` / Debug / Microsoft.Testing.Platform 进程内 MSTest 业务项目及其直属测试项目。匹配的测试项目内改动与业务改动一起验证；跨目标构建、无法唯一配对或其他运行方式不视为通过。VSTest 依赖测试进程间的 TCP 监听；禁止联网的沙箱可能拦截它，不能为此放宽沙箱。先在仓库根的 `.ai-specs-checks.json` 中预先提交 `dotnet` 对象，将业务项目相对路径映射到直接引用它的测试项目相对路径。不要用本轮临时更改的映射证明测试覆盖。
- 用 `python3 "<SPEC_ROOT>/hooks/dotnet_verify.py" --root "<项目仓库绝对路径>" --owner "src/App.csproj" --suite "tests/App.Tests.csproj" "src/Order.cs"`，末尾列全这一对业务与测试项目的改动路径。把无法执行的用例留作阻塞，不以剩余用例通过代替。出具当前完整结果后再交付。缺 SDK、项目归属不明、未支持的运行方式或测试失败都不能报验证通过。

维护者可运行 `python3 hooks/test_dotnet_acceptance.py`，用独立合成项目复验实际 .NET 执行与脚本化 Hook 门禁；这不代替真实宿主验收。运行方式与 TRX 参数见 [微软 MSTest 运行指南](https://learn.microsoft.com/en-us/dotnet/core/testing/unit-testing-mstest-running-tests)及 [MTP 测试报告](https://learn.microsoft.com/en-us/dotnet/core/testing/microsoft-testing-platform-test-reports)。
