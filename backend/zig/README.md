# Zig：区分溢出拒绝与有意回绕

路径基准：规范路径相对规范库根 <SPEC_ROOT>；命令中的业务路径相对业务 Git 根目录。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

修改 Zig 的窄整数计数时，先确认溢出是否允许。如果业务要求拒绝并保留旧值，用 `@addWithOverflow` 检查再更新，不以普通加法在 Debug 中可能触发的检查替代业务错误。如果线协议明确规定序列号取模，才用 `+%`；没有这个约定，不把回绕或饱和当作成功。参见 [Zig 0.17.1 语言参考](https://ziglang.org/documentation/0.17.1/#addWithOverflow)。

验收同时检查：最大可接受值能更新；首次溢出返回业务错误并保留旧值；协议的最大序列号按约定回到零。使用交付模式再测一次，不能只依赖 Debug 的检查。

## 怎样确认

自动验收只覆盖 Linux Zig 0.17.1 无外部依赖的单模块项目，唯一 Zig 源码为 `src/root.zig`，其中含完整内联测试。不覆盖 `zig build`、多文件模块或外部依赖。由项目维护者在项目根提交 `.ai-specs-zig.json`，内容为 `{"profile":"zig-single-module"}`。

在业务 Git 根运行；替换规范库绝对路径与业务模块目录。项目在 Git 根时用 `--project .`。

```sh
python3 /path/to/spec/hooks/zig_verify.py --root "$PWD" --project Counter Counter/src/root.zig
```

门禁从当前 Git 输入全新构建，在 Debug 和 ReleaseFast 分别执行完整内联测试。两次用例清单要一致且全部通过；无用例、跳过、筛选、缺工具或旧结果都不能通过。
