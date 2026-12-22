# Dart：开发与验证

路径基准：规范路径相对规范库根 <SPEC_ROOT>；验证命令中的业务路径相对业务 Git 根目录。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

## 并发任务失败、结果与收尾

修改 Dart 源码并涉及多个异步任务时，先明确调用者需要什么：只取全部成功的结果，可用 `Future.wait`；需要分别处理成功值和错误，可用 record 的 `.wait`，从 `ParallelWaitError` 读取各任务的结果。不要把 `eagerError: true` 当成取消：它只把第一个错误更早交还调用者，其他任务仍可继续。需要禁止后续副作用时，由调用者负责发停止信号，任务在提交副作用前检查信号。已经提交的副作用要按业务约定处理，不能假定发信号会撤销。

实测方法：让第二个任务到达等待点，令第一个失败，再放行第二个。分别核对未传停止信号时任务仍完成、已传信号且尚未提交时不会产生副作用，以及保留部分结果时成功值与失败位置都正确。

参考 [Future.wait](https://api.dart.dev/dart-async/Future/wait.html) 和 [Dart 并行等待](https://api.dart.dev/dart-async/ParallelWaitError-class.html)。

## 拒绝越界的日历日期

接口只收 `YYYY-MM-DD` 日历日期时，先确认完整文本为约定格式，再分别读取年、月、日。不要以 `DateTime.parse` 成功或 `tryParse` 非空当作有效日期：越界部分可能被进位，例如 `2020-01-42` 会变为 `2020-02-11`。

用标准库校验时，按合同先核对年份范围，构造 `DateTime.utc(year, month, day)`，再比较 `.year`、`.month`、`.day` 是否和原字段全部相同；不相同则拒绝。UTC 构造只用于校验日历字段，不把不带时刻的业务日期解释为 UTC 时间点。走实际导入或保存入口核对合法闰日、非闰年的同一天、越界月日以及混入其他格式；失败不得产生改写后的记录。参见 [Dart DateTime.parse](https://api.dart.dev/dart-core/DateTime/parse.html)。

## 惰性 Iterable 不是写入步骤

Dart 的 `Iterable.map` 不会在创建结果时执行回调，也不会缓存转换结果。消费方可以不读、只读一部分或读多次。如果回调里有写文件、更新状态等动作，可能一次也不发生，也可能重复发生。

需要在当前操作内处理整批输入时，先验证数据，再用明确的循环执行副作用，把显示结果作为独立值返回；不让调用方遍历结果时才触发写入。只有纯转换按需读取时才保留惰性迭代；需要立即得到转换结果的列表时可对纯转换调用 `toList()`。这不保证磁盘失败时可撤销部分写入，要求整批原子发布时仍须单独设计发布边界。

走真实入口验收：不读取返回值时文件也已有预期记录，遍历返回值两次不会重复追加，空输入和校验失败符合契约。参见 [Dart Iterable.map](https://api.dart.dev/dart-core/Iterable/map.html)。

## 怎样确认

自动门禁只覆盖 Linux 的独立 Dart 3.14.4 包、锁定的 `package:test` 1.34.0 和默认 VM 套件。业务源码在 `lib/`，全套用例在 `test/` 且以 `_test.dart` 结尾。Flutter、浏览器、工作区、Git 或路径依赖、构建钩子、测试或依赖自定义配置不在本自动范围。

由项目维护者在包根提交 `.ai-specs-dart.json`，内容为 `{"profile":"dart-vm-package-test"}`，并提交 `pubspec.lock`。先按项目的依赖安装流程准备已批准的本地 `PUB_CACHE`；下述验收不联网，缺依赖就阻塞。项目位于业务 Git 根时用 `--project .`。

```sh
python3 /path/to/spec/hooks/dart_verify.py --root "$PWD" --project Worker Worker/lib/workers.dart
```

验证命令列出本轮命中的全部 Dart 文件。从当前 Git 输入重新运行 VM 套件，每个用例文件都要有真实结果。筛选、错误、跳过、重试、零用例或旧结果都不算通过。套件通过仍不证明业务行为覆盖完整；按改动类型核对上面的并发行为或日期边界。
