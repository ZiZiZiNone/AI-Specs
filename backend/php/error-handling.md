# PHP 错误与异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则与正反示例

1. **领域异常统一基类**：继承统一 `DomainException` 携带稳定整型业务错误码 `errorCode` 与安全上下文数组（参考 `backend/php/test/src/Exceptions.php`），禁止裸抛 `new \Exception('fail')`。
2. **禁吞异常与 SQL 脱敏**：禁止空 `catch (Throwable $e) {}`；仓储层不私自重试，捕获底层 PDO 异常后映射为领域异常且不泄露原始 SQL 绑定参数。

```php
// ✅ 正例：语义明确、带稳定业务码与安全上下文
throw new ConflictException('Idempotency key payload mismatch', ['userId' => $input->userId]);

// ❌ 反例：裸抛通用异常或吞掉异常
try { $this->repo->insert(...); } catch (\Throwable $e) {}
```

## JSON 解析失败与合法空值分开处理

PHP 7.3 及以上，直接解码原始 JSON 时优先用 `json_decode($body, false, 512, JSON_THROW_ON_ERROR)`。默认解码失败可返回 `null`，而合法 JSON 文本 `null` 也会得到同样的值。将 `JsonException` 映射为项目契约规定的解析错误，不把原请求正文或堆栈返回给用户。若框架已负责解码，沿用框架的错误入口，不在业务层重新解析。

成功解码后再验证合同是否允许空值以及要求何种顶层形状。必须区分对象与列表时，不要先用关联数组模式抹平两者；例如 `{}` 与 `[]` 在关联数组模式下都可能变成空数组。验收分别用合法 `null`、`{}`、`[]`、合法数字 `0` 和畸形 JSON，确认解析错误不进入业务处理，合法值则按合同判定。参考 [PHP json_decode 手册](https://www.php.net/manual/en/function.json-decode.php)。

## JSON 完整编码通过后再发布结果

PHP 7.3 及以上，如果接口或文件合同要求完整 JSON，先用 `json_encode($payload, JSON_THROW_ON_ERROR)` 得到完整字符串，再开始写响应或替换文件。默认失败会返回 PHP 的 `false`（不是合法 JSON 文本 `false`）；把失败值直接交给文件写入可能清空原文件。用 `JsonException` 按合同报告编码失败，不发布空内容或猜测值。

不允许丢数据时不要加 `JSON_PARTIAL_OUTPUT_ON_ERROR`：它优先于 `JSON_THROW_ON_ERROR`，部分字段可能被替换而整条写入仍成功。也不为让编码通过而擅自替换或丢弃非法 UTF-8。如果框架负责序列化，确认它也不会把失败的结果当成功发布。验收实际输出的合法 `null`、`false`、`0` 和中文；非法 UTF-8、`NaN` 或无穷须返回错误，文件导出还要重读并确认旧内容未变。参见 [PHP json_encode](https://www.php.net/manual/en/function.json-encode.php) 与 [JSON 选项](https://www.php.net/manual/en/json.constants.php)。

## 检查清单

- [ ] 全部业务异常继承统一 `DomainException` 并携带业务码
- [ ] 无空 `catch` 块，异常响应不泄露内部堆栈与 SQL 原文

## 空文件写入成功可以返回 0 字节

用 `file_put_contents` 写一份已经准备好的字符串时，用 `$written === false` 判断写入失败，不用 `if (!$written)`：合同允许空文件时，写入成功会返回整数 0。若必须完整写入，另外核对返回值是否等于 `strlen($payload)` 的字节数，不按字符数判断。若目标不能被覆盖成半成品，先写候选文件，通过检查后再按项目约定发布；不要直接写入旧成品后才发现失败。

从实际导出入口验收合法空文件、文本 `"0"`、多字节内容和目标不可写；既检查返回状态，也重新读取目标内容。无内容和写入失败不是同一个结果。参见 [PHP file_put_contents](https://www.php.net/manual/en/function.file-put-contents.php)。
