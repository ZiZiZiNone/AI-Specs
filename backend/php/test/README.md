# PHP 最小可运行参考切片（v2.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

零第三方依赖的 PHP 8.2+ 工程，演示 `BE-101` 至 `BE-107` 完整落地：
- `TransactionManagerInterface` 依赖倒置 + 嵌套事务拦截
- 复合幂等键 `(user_id, idempotency_key)` + 全字段载荷哈希 + TTL 过期
- `pageSize > 100` 截断为 `100` + 白名单排序 + `OrderController::list()` / `OrderService::list()` 全链路打通
- 领域异常统一携带业务错误码与安全上下文；测试脚本无 `global` 变量

示例控制器只接受整型数量、单价、页码和每页条数。分页字段省略才使用默认值；显式空值、浮点数、布尔值和数字字符串都会被拒绝。真实 HTTP 查询参数若是字符串，先按接口格式解析，不要直接强制转换。

查询超过末页的页码会保留请求页码并返回空列表；示例先判定是否超过末页，再计算有数据的页所需的偏移量。

## 验证参考工程

准备 Python 3 和 PHP 8.2 或更新版本。不用安装 Composer 依赖，也不用启动服务或数据库。

在 AI-Specs 根目录（有 `scripts/` 的那一层）运行：

```bash
python3 scripts/check-all.py --stack php
```

看到 `1/1` 通过且命令成功退出，表示参考工程的 PHP 语法检查和单元测试都通过。缺少 PHP 或任何一项检查失败，命令都会报错。这不会检查你的业务项目。
