# PHP 测试规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

通用原则见 `common/rules/test.md`「规则」，无法执行时按 `common/protocol/final-gate.md`「无法验证时的处理」声明。

## 规则

1. **隔离可测与时钟注入**：通过构造函数注入 `callable(): int` 时钟与内存 Fake 仓储，实现毫秒级确定性单测；测试脚本同样禁止使用 `global` 变量（封装在 `TestRunner` 或 PHPUnit/Pest 类中）。
2. **业务项目提交前**：用 `php -l` 检查项目的 PHP 源码和测试文件，运行项目测试套件，并实际运行项目选用的格式检查（Pint 或 PHP-CS-Fixer）和静态分析（PHPStan 或 Psalm）。缺少所选工具或未运行，标为阻塞；不能用其他检查的通过结果代替。
3. **只验证本库参考工程**：按[参考工程说明](test/README.md#验证参考工程)运行。它只验证参考代码的 PHP 语法和单元测试，不要求 Composer，也不证明业务项目通过。

```php
// ✅ 正例：注入可控时钟测试 TTL 过期
$now = 1763884800;
$service = new OrderService($repo, $tx, static function () use (&$now): int { return $now; });
$now += OrderService::DEFAULT_IDEMPOTENCY_TTL + 60;
```

## 检查清单

- [ ] 全量 `.php` 文件通过 `php -l` 与单元测试
- [ ] 测试代码无 `global` 变量、无真实外网与系统时钟依赖
