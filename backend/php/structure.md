# PHP 项目目录结构规范（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 标准分层布局

```text
src/
├── Controller/      # 薄入口：基础格式解析、调用 Service、输出信封
├── Service/         # 业务规则、细粒度鉴权（BE-105）、事务与幂等编排
├── Repository/      # 仓储接口与参数化存储实现（不承载业务规则）
├── DTO/             # final readonly 输入/查询/输出对象
└── Exception/       # 统一 DomainException 层级
test/                # 独立可运行单测与集成测试
```

## 依赖方向红线
- 严格单向：`Controller → Service → RepositoryInterface ← ConcreteRepository`；表单请求/入口校验只做格式校验，业务存在性与资源归属授权统一归 Service（`BE-105`）。

## PHP 的查询列表要用接口约定的编码

若 PHP 接口约定由 `$_GET` 或 `parse_str` 读取查询列表，发送端可采用 `tag[]=a&tag[]=b`，接收端按列表检查元素类型，并按合同处理未提供、空字符串及重复值。不要把 `tag=a&tag=b` 当作等价替换：PHP 会只保留同名普通键的一项，事后把它包成数组也找不回丢掉的值。

如果现有接口已承诺不带方括号的同名多值，保留原合同，在常规对象解析合并键之前使用保留多值的查询解析入口；不要无声改变客户端的格式。验收从实际查询文本读到最终筛选值，覆盖无值、单值、多值、重复值、允许的空串、`"0"`、中文及加号，并拒绝不符合约定的输入形状。参见 [PHP parse_str](https://www.php.net/manual/en/function.parse-str.php)。

## 布尔输入：区分未传、有效值和非法值

在表单、查询参数或 JSON 入口按接口声明的取值校验，转成布尔值后才交给业务层。对可选字段，未传可以走默认值；显式 `false` 必须保留。空字符串、`null`、数组或其他拼写只有在合同明确允许时才接收，不能把非法值当成未传。

- **JSON**：合同要求布尔类型时，用 `is_bool` 检查解码后的字段；只接收 `true`、`false`，不接收字符串 `"false"` 或数字 `0`。允许未传但不允许 `null` 时，先检查字段是否存在（对象用 `property_exists`，数组用 `array_key_exists`），不要用 `isset` 合并这两种情况。
- **查询参数或表单**：按合同列出的字符串精确映射。例如只允许 `"true"` / `"false"`，用 `match`，其他值返回字段错误。不要强转 `(bool) "false"`，PHP 会得到 `true`。若合同需要更宽的词表才考虑 `FILTER_VALIDATE_BOOL`；默认结果不能区分非法字串与否定值，使用 `FILTER_NULL_ON_FAILURE` 后也仍需单独决定是否接收空字符串等额外值。

从实际入口分别验收未传、显式真和假、空值、非法字串及数组。查 [PHP 布尔类型](https://www.php.net/manual/en/language.types.boolean.php)和[过滤器常量](https://www.php.net/manual/en/filter.constants.php)。

## 兼容旧 JSON 数字编号时保留精确整数

新接口中只用于识别、不参与运算的超大编号用十进制字符串。若旧 JSON 合同已允许以数字或字符串传入整数编号，在 PHP 解码时同时指定 `JSON_THROW_ON_ERROR | JSON_BIGINT_AS_STRING`：超出 PHP 整数范围的 JSON 整数可作为字符串保留，不先转成浮点；范围内的整数仍是 `int`。只对目标编号字段统一成字符串，先区分解码类型，只转换 `int`，再按合同校验十进制格式和长度。拒绝不允许的小数、指数形式、空值和布尔值；不要用浮点再转字符串恢复编号。

严格只允许 JSON 字符串的接口不能靠启用此选项后的 `is_string` 证明原字段带引号：超大数字也可能被解成字符串。若合同还约束数字原文（例如不允许 `-0`），用保留数字词法的解析入口核验；解码后的值不能证明原文。已有接口按自身类型合同解析，不为兼容无声放宽。走实际导入入口核对平台整数范围两侧、相邻大整数、合法文本和无效字段，确认编号逐位保真、失败不覆盖旧结果。参见 [PHP json_decode](https://www.php.net/manual/en/function.json-decode.php)。

### 导出时按合同保留编号的字符串类型

PHP 导出包含编号、邮编或目录标签的 JSON 时，按接口合同给字段定类型。即使编号由数字组成，需要原文的字段也保持字符串。不对整份响应启用 `JSON_NUMERIC_CHECK`：它会把看起来像数的字符串改成 JSON 数值，可能丢掉前导零、改写指数形式或使长编号丢精度。它也会转换嵌套字段；不能把它当作给某个数量补类型的选项。

只有合同声明为数值的字段才校验范围并显式转换，序列化时正常使用 `json_encode`。通过实际响应或导出文件验收字符串编号及其原文、合法的数值零和布尔假；至少包含带前导零、全数字长编号、类似指数的文本及嵌套字段。参见 [PHP JSON_NUMERIC_CHECK](https://www.php.net/manual/en/json.constants.php#constant.json-numeric-check)。

## JSON 边界：列表与映射

先确认接口承诺的是列表（JSON 数组）还是按键查找的映射（JSON 对象）。筛选用符合业务含义的条件；例如只排除缺失值就用 `$value !== null`。不要用不带条件的 `array_filter` 去除缺失值：它也会删除合法的 `0`、`"0"` 和 `false`。

- **列表**：`array_filter` 保留原键。删除元素产生断号后，在序列化边界用 `array_values` 重排为从 0 开始的连续下标，保持顺序，让空列表仍是 `[]`。
- **映射**：保留原键，不调用 `array_values`。若直接用 `json_encode` 且契约要求对象，可仅在该映射的序列化边界转为对象；即使输入为空或键恰好为 `0, 1, ...`，也应返回对象，不把它变成列表。序列化器已有形状保证时，不重复转换。

两组记录需要按键覆盖时，先确认键是业务标识，不是列表位置。已验证的增量允许添加新键、且同键整条记录以后者为准时，用 `array_replace($base, $updates)`。例如货位 17 的新记录仍放在键 17，键 42 的旧记录不受影响。`array_merge` 会给整数键重新编号，不能用于这种映射；它适合追加普通列表。若合同禁止新增键或要求逐字段合并，先检查允许的键或按合同合并字段，不用整条覆盖代替。

映射合并的测试应按原键读取实际输出：覆盖不连续整数键、同键替换、只存在于一侧的键和空输入。若合同允许 `null`，还要区分键仍存在且值为 `null` 与键不存在。参见 [array_replace](https://www.php.net/manual/en/function.array-replace.php) 和 [array_merge](https://www.php.net/manual/en/function.array-merge.php)。

### 局部更新映射时按字段决定是否替换列表

合同约定「对象只更新给出的字段，列表字段一旦给出就整组替换」时，先校验已知字段和类型，再显式组装新值。例如只给出设置的一项就保留同组其他设置；给出列表就直接赋整个列表，`[]` 明确清空，缺字段才沿用旧值。允许传 `null` 清除字段时，用 `array_key_exists` 或 `property_exists` 区分它与省略。JSON 对象和列表的形状有业务区别时，可先按对象模式解码并验证，不等转成 PHP 关联数组后才猜测空容器类型。

不要用一次 `array_replace_recursive` 代替上述合同：它会递归按下标替换列表，较短的新列表可能留下旧尾部，空列表也可能没清掉。直接对整个对象浅覆盖又可能丢掉未提交的子字段。合同确实要按位置局部更新列表时，才按位置处理并验明下标。用实际写入入口核对省略列表、缩短及清空、只改一个子字段、显式 `null`、合法 `false` 和错误形状；失败须保留旧结果。参见 [PHP array_replace_recursive](https://www.php.net/manual/en/function.array-replace-recursive.php) 与 [PHP json_decode](https://www.php.net/manual/en/function.json-decode.php)。


验收读取实际 JSON，区分数组和对象。在 PHP 测试中可用 `json_decode($body, false, 512, JSON_THROW_ON_ERROR)` 检查类型；关联数组模式会把对象也解成 PHP 数组。列表至少测“筛掉中间元素、保留合法零值或布尔值、空列表”；映射至少测“保留键、连续数字键、空对象”。见 PHP 手册的 [array_filter](https://www.php.net/manual/en/function.array-filter.php) 、[json_encode](https://www.php.net/manual/en/function.json-encode.php) 和 [json_decode](https://www.php.net/manual/en/function.json-decode.php)。

### 并列列表按位置配对前先核对形状和长度

接口若确实用两份列表表达同一批记录的两个字段，先用 `array_is_list` 核对两边都是从 0 起的连续列表，再比较 `count`；任何不符都拒绝整批。JSON 输入先保留数组与对象的区别；不能只在关联数组解码后判断形状，因为空对象或连续数字键对象也可能变成 PHP 列表。在 PHP 中，多数组 `array_map` 会把较短的数组补到最长，并按迭代顺序配对，不能证明输入一一对应。补出来的 `null` 和原文明确给出的合法 `null` 在回调里无法区分。长度相等也不能证明两张按业务键组织的映射可按位置合并；映射按实际键匹配。能设计接口时优先让每条记录同时携带自身字段。

验收从实际导入看配对次序和最终输出：覆盖正常列表、合法 `null`、零、空字符串、双方为空、任一方更短、带空洞或非连续键的输入。形状错误不得覆盖旧结果。参见 [PHP array_map](https://www.php.net/manual/en/function.array-map.php) 与 [array_is_list](https://www.php.net/manual/en/function.array-is-list.php)。

### 每条输入都必须进入业务索引时逐条校验

把记录按业务编号建成一对一映射时，若合同要求每条都有效且不允许重复，逐行检查记录形状、编号与取值字段，再写入新映射。不要把 `array_column($rows, $valueKey, $idKey)` 当成校验：缺取值字段的记录会被跳过，仅缺编号的记录可能得到自动生成的整数键，重复的输出键会覆盖先前的值。只有输入已经满足这些约束，或合同有意允许这些行为时，才用它做提取。

先按合同校验编号类型；有规范化时，在转换成最终键之后、写入之前查重。允许 `null` 作为值时，用 `array_key_exists` 区分缺字段与显式空值，也用它检查已写入且值为 `null` 的键；不能用 `isset` 把该键判成不存在。错误指出记录序号和字段。用实际结果验收缺编号、缺取值字段、重复编号、错误编号类型、合法的 0、`false` 或 `null` 及空输入；若要求整批成功，坏记录不得覆盖旧结果。参见 [PHP array_column](https://www.php.net/manual/en/function.array-column.php) 和 [PHP 数组键](https://www.php.net/manual/en/language.types.array.php)。

## CSV 文件显式使用同一转义规则

若文件契约使用双写引号来表示字段内的引号，PHP 读写两端都显式指定 `escape: ''`：`fgetcsv($input, escape: '')` 与 `fputcsv($output, $fields, escape: '')`。分隔符、引号和行尾使用文件契约规定的值。默认反斜杠转义可能把正文字段尾部的反斜杠当成转义开头；PHP 8.4 起省略这个参数也会产生弃用提示。只有既有来源明确使用另一种格式时，才为它配置相应解析器，不无声改变已经约定的文件格式。

`fgetcsv` 返回的 `[null]` 表示读到空白行，不是 `false`，也不等同于字段是空字符串。是否跳过由文件契约决定。另行校验列数与有效字段；读取失败不能当作正常空行或成功读完。用写出后重新打开的实际文件验收：引号、逗号、引号中的换行、字段末尾反斜杠、空字段、空白行和文件结束。参见 [PHP fgetcsv](https://www.php.net/manual/en/function.fgetcsv.php) 与 [PHP fputcsv](https://www.php.net/manual/en/function.fputcsv.php)。

## 检查清单

- [ ] 所有文件顶部声明 `declare(strict_types=1);`
- [ ] 可运行最小切片见 `backend/php/test/`

- 核心红线：控制器只解析输入、调用服务、返回资源，禁止业务判断与模型直调。
