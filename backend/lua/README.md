# Lua：遍历有空位的队列

路径基准：规范路径相对规范库根 <SPEC_ROOT>；命令中的业务路径相对业务 Git 根目录。

事件连续存放时用 `ipairs`，不另存长度。如果撤销会留下空位且后续事件仍须执行，优先保持紧凑队列；若业务依赖原索引，则独立保存末尾索引，按索引递增遍历，只用 `~= nil` 排除空位。如果 `false` 是合法值，也必须消费。不要用 `ipairs` 扫过空位，或用 `#table` 推算稀疏队列的长度。参见 [Lua 5.5 手册](https://www.lua.org/manual/5.5/manual.html#3.4.7)及 [ipairs](https://www.lua.org/manual/5.5/manual.html#pdf-ipairs)。

实测至少覆盖空队列、连续队列、中间空位后仍有事件；如果允许 `false`，把它放在后续事件前，确认不被漏掉且顺序不变。

## 怎样确认

自动验收仅覆盖 Linux Lua 5.5.1 的独立纯 Lua 项目：业务代码放在 `src/`，`tests/suite.lua` 返回一个表，表的每个键以 `test` 开头并对应一个测试函数。维护者在项目根提交 `.ai-specs-lua.json`，内容为 `{"profile":"lua-luaunit"}`，并将 [LuaUnit 3.5 的单文件库](https://github.com/bluebird75/luaunit/blob/9678c933e71cb26adcdfa6cf1baceb926398eb48/luaunit.lua)及其许可证随项目保存，库放在 `vendor/luaunit.lua`。测试可用 `require("luaunit")`，不自行运行测试器。其它构建配置、LuaJIT、Luau 和依赖游戏引擎的测试不在此自动验收范围。

在业务 Git 根运行。替换规范库路径、项目目录及所有本轮改动的 Lua 文件；项目即 Git 根时用 `--project .`。

```sh
python3 /path/to/spec/hooks/lua_verify.py --root "$PWD" --project Queue Queue/src/events.lua Queue/tests/suite.lua
```

门禁从当前 Git 输入新建副本，运行所有导出的测试；零用例、跳过、提前退出、库或解释器不匹配、过期结果都不算通过。通过只证明这些用例实际执行，不证明游戏引擎或部署结果。
