# Ruby 开发与验收

路径基准：规范路径相对规范库根 <SPEC_ROOT>；验证命令中的业务路径相对业务 Git 根目录。

通用后端红线（`BE-101` 至 `BE-108`）与安全底线见 `backend/rules/core-principles.md` 与 `common/rules/security.md`；本页仅补充本语言窄范围规则与验证。

## 读取工作线程的结果

需要处理并发时，先判断是否真的需要线程。不需要并行时直接调用业务函数，异常会直接交给调用方。需要线程且本次结果取决于它时，持有句柄并用 `Thread#value` 取实际值。只收到“已结束”的信号并不代表工作成功；线程的日志也不能替代调用方处理失败。只等结束、不需要值时，可用 `Thread#join`，它也会向调用方抛出线程中未处理的异常。参见 [Ruby Thread 文档](https://ruby-doc.org/3.4/Thread.html)。

验收用同一个入口检查两个结果：正常输入返回实际业务值；线程中的失败经调用方转成明确失败，不能仍报成功。如果结果确实属于后续独立任务，只确认“已提交”，另查处理结果。

## 为每个分组单独创建数组

按键收集多条记录时，不用 `Hash.new([])`：所有缺键读到同一个数组，而且修改这个默认数组不会把键写进 Hash。对每个新键创建并保存独立数组，例如 `groups = Hash.new { |h, key| h[key] = [] }`，再用 `groups[key] << item` 追加。只有 `{ [] }` 而没有赋值也不会登记键。若只是按键分组并保留原元素，可以直接用 `group_by`。

上述块会在用 `groups[key]` 读缺键时创建条目；只想查询而不新增时，用 `groups.fetch(key, [])`。从实际收集入口验收首次出现的键、同键多项、两个分组互不影响、合法零、空批次及查询缺键不插入。参见 [Ruby Hash 默认值](https://docs.ruby-lang.org/en/3.4/Hash.html#class-Hash-label-Default+Values)。

## 只去掉缺值时保留明确的 false

如果导出要求只去掉 `nil`，保留 `false` 等有效值，不使用 `filter_map`：它会同时丢掉两者。先提取再去除空值，例如 `rows.map { |row| row[:enabled] }.compact`，会保留 `false` 和其余值的相对顺序，但删除元素后下标会变化。若下标本身有业务含义，保留原位置并按合同表达缺失。若合同要区分缺键和显式传入 `nil`，先检查键是否存在，不能用 `compact` 合并这两种含义。若本来就要排除所有假值，仍可用 `filter_map`。

用实际消费者或导出结果核对混合值、只有 `nil`、空列表；另测合同允许的 `false`、零和空字符串。不要只核对条数。参见 [Ruby Enumerable#filter_map](https://docs.ruby-lang.org/en/3.4/Enumerable.html#method-i-filter_map) 和 [Array#compact](https://docs.ruby-lang.org/en/3.4/Array.html#method-i-compact)。

## 十进制文本显式指定基数

文本合同是十进制整数时，用 `Integer(text, 10)`，不依赖 `Integer(text)` 的基数推断。例如合同允许前导零时，`"010"` 应是十进制 10，不是八进制 8。对格式有限制的字段，转换前先按合同检查整段原文。例如允许一至四位 ASCII 数字且允许前导零时，可用 `/\A[0-9]{1,4}\z/`。显式基数不能替代格式校验；不要让符号、空白或下划线等合同未授权的写法通过。若字段只用于识别且前导零有意义，保留字符串而不是转换整数。

从实际导入入口分别验收 `"010"`、`"0009"`、合法零、上界和不可接受的其他基数拼写。核对最终数据，而不仅看解析成功；整批失败时确认旧结果不变。参见 [Ruby Kernel.Integer](https://docs.ruby-lang.org/en/3.4/Kernel.html#method-i-Integer)。

## 怎样确认

自动门禁只覆盖 Linux 上独立的 Ruby 3.4.13 项目，使用发行版附带的 Minitest 5.25.4。业务文件在 `lib/`，全套用例文件在 `test/` 且以 `_test.rb` 结尾。不纳入 Rails、Bundler、RSpec 或其他目录布局。

若这就是项目既有的完整套件，由项目维护者在项目根提交 `.ai-specs-ruby.json`，内容为 `{"profile":"ruby-minitest-lib-test"}`。从业务 Git 根运行下列命令，替换规范库绝对路径与项目目录，并列出全部命中 Ruby 文件；项目位于 Git 根时，用 `--project .`。

```sh
python3 /path/to/spec/hooks/ruby_verify.py --root "$PWD" --project Worker Worker/lib/worker.rb
```

缺工具、筛选用例、未执行断言、零用例、跳过、失败、只拿旧结果、未加载改动文件或不是已提交的项目声明，都不算通过。加载文件本身不证明改动的业务行为已覆盖，仍要核对上述正反结果。
