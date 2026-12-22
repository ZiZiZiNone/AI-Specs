# C# / .NET 规则

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

- 业务逻辑保持可独立测试，不依赖启动 HTTP 服务或连接真实数据库。涉及基础设施时，再按生效的入口补集成验收。
- 核对改动文件确实由目标项目编译，且测试项目确实引用该项目。不能用其他项目通过、未执行用例、过滤用例或旧编译产物证明当前改动通过。

## JSON 局部更新：保留字段是否出现的信息

先按接口约定区分三种情况：字段未出现则不改原值，显式 `null` 只有在允许清空时才清空，出现且给出有效值时更新。错误类型或不允许的 `null` 返回字段错误，不能当成未传。空字符串是否可用另按该字段的约定判断。

单个 `string?` 等可空属性不能单独记录“未出现”和“显式 null”；把它标成必填也不能同时表达两种可用分支。可沿用项目已有的字段出现标记；若用 `System.Text.Json` 的 `JsonElement` 读入，在确认根是对象后，用 `TryGetProperty` 判断字段出现，再检查 `ValueKind`。校验后把“保留 / 清空 / 设置”的动作交给业务层，不让业务层猜 JSON 表达。

用相同原值分别验收未传、显式 null、合法更新和错误类型；若一个字段允许清空而另一个不允许，分别验证其行为。见 [JsonElement.TryGetProperty](https://learn.microsoft.com/en-us/dotnet/api/system.text.json.jsonelement.trygetproperty?view=net-10.0) 和 [System.Text.Json 必填属性](https://learn.microsoft.com/en-us/dotnet/standard/serialization/system-text-json/required-properties)。

## 十进制输入：显示区域与传输格式分开

机器接口若声明点号小数、没有千位分组，解析文本时指定 `CultureInfo.InvariantCulture` 和只允许合同所需符号的 `NumberStyles`。例如合同允许前置符号和小数点、不允许分组或指数时，可用 `NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint`。只换成 invariant 并保留默认数字样式仍可能接收分组符；例如把 `"12,75"` 的逗号当分组符，得到 `1275` 而非拒绝。

界面接受本地化输入时，按界面明确的区域及格式解析，再按接口约定发送。必须检查 `TryParse` 返回值，失败不等于零。若合同另行限制精度、小数位、符号或原始文本形状，要单独校验；解析成功本身不代表这些限制均满足。验收在不同进程区域下读同一机器输入，并分别测零、格式错误、溢出与界面区域的有效输入。见 [Decimal.TryParse](https://learn.microsoft.com/en-us/dotnet/api/system.decimal.tryparse?view=net-10.0) 和 [NumberStyles](https://learn.microsoft.com/en-us/dotnet/api/system.globalization.numberstyles?view=net-10.0)。

## 怎样验证

- 此门禁仅接受已获授权的、单目标 `net10.0` / Debug / Microsoft.Testing.Platform 进程内 MSTest 业务项目及其直属测试项目。匹配的测试项目内改动与业务改动一起验证；跨目标构建、无法唯一配对或其他运行方式不视为通过。VSTest 依赖测试进程间的 TCP 监听；禁止联网的沙箱可能拦截它，不能为此放宽沙箱。先在仓库根的 `.ai-specs-checks.json` 中预先提交 `dotnet` 对象，将业务项目相对路径映射到直接引用它的测试项目相对路径。不要用本轮临时更改的映射证明测试覆盖。
- 用 `python3 "<SPEC_ROOT>/hooks/dotnet_verify.py" --root "<项目仓库绝对路径>" --owner "src/App.csproj" --suite "tests/App.Tests.csproj" "src/Order.cs"`，末尾列全这一对业务与测试项目的改动路径。把无法执行的用例留作阻塞，不以剩余用例通过代替。出具当前完整结果后再交付。缺 SDK、项目归属不明、未支持的运行方式或测试失败都不能报验证通过。

维护者可运行 `python3 hooks/test_dotnet_acceptance.py`，用独立合成项目复验实际 .NET 执行与脚本化 Hook 门禁；这不代替真实宿主验收。运行方式与 TRX 参数见 [微软 MSTest 运行指南](https://learn.microsoft.com/en-us/dotnet/core/testing/unit-testing-mstest-running-tests)及 [MTP 测试报告](https://learn.microsoft.com/en-us/dotnet/core/testing/microsoft-testing-platform-test-reports)。
