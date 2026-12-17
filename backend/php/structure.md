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

## 布尔输入：区分未传、有效值和非法值

在表单、查询参数或 JSON 入口按接口声明的取值校验，转成布尔值后才交给业务层。对可选字段，未传可以走默认值；显式 `false` 必须保留。空字符串、`null`、数组或其他拼写只有在合同明确允许时才接收，不能把非法值当成未传。

- **JSON**：合同要求布尔类型时，用 `is_bool` 检查解码后的字段；只接收 `true`、`false`，不接收字符串 `"false"` 或数字 `0`。允许未传但不允许 `null` 时，先检查字段是否存在（对象用 `property_exists`，数组用 `array_key_exists`），不要用 `isset` 合并这两种情况。
- **查询参数或表单**：按合同列出的字符串精确映射。例如只允许 `"true"` / `"false"`，用 `match`，其他值返回字段错误。不要强转 `(bool) "false"`，PHP 会得到 `true`。若合同需要更宽的词表才考虑 `FILTER_VALIDATE_BOOL`；默认结果不能区分非法字串与否定值，使用 `FILTER_NULL_ON_FAILURE` 后也仍需单独决定是否接收空字符串等额外值。

从实际入口分别验收未传、显式真和假、空值、非法字串及数组。查 [PHP 布尔类型](https://www.php.net/manual/en/language.types.boolean.php)和[过滤器常量](https://www.php.net/manual/en/filter.constants.php)。

## JSON 边界：列表与映射

先确认接口承诺的是列表（JSON 数组）还是按键查找的映射（JSON 对象）。筛选用符合业务含义的条件；例如只排除缺失值就用 `$value !== null`。不要用不带条件的 `array_filter` 去除缺失值：它也会删除合法的 `0`、`"0"` 和 `false`。

- **列表**：`array_filter` 保留原键。删除元素产生断号后，在序列化边界用 `array_values` 重排为从 0 开始的连续下标，保持顺序，让空列表仍是 `[]`。
- **映射**：保留原键，不调用 `array_values`。若直接用 `json_encode` 且契约要求对象，可仅在该映射的序列化边界转为对象；即使输入为空或键恰好为 `0, 1, ...`，也应返回对象，不把它变成列表。序列化器已有形状保证时，不重复转换。

验收读取实际 JSON，区分数组和对象。在 PHP 测试中可用 `json_decode($body, false, 512, JSON_THROW_ON_ERROR)` 检查类型；关联数组模式会把对象也解成 PHP 数组。列表至少测“筛掉中间元素、保留合法零值或布尔值、空列表”；映射至少测“保留键、连续数字键、空对象”。见 PHP 手册的 [array_filter](https://www.php.net/manual/en/function.array-filter.php) 、[json_encode](https://www.php.net/manual/en/function.json-encode.php) 和 [json_decode](https://www.php.net/manual/en/function.json-decode.php)。

## 检查清单

- [ ] 所有文件顶部声明 `declare(strict_types=1);`
- [ ] 可运行最小切片见 `backend/php/test/`

- 核心红线：控制器只解析输入、调用服务、返回资源，禁止业务判断与模型直调。
