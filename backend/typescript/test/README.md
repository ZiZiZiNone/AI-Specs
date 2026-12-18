# TypeScript / Node.js 后端最小可运行参考切片（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

示例订单只接受正安全整数的件数、分单位单价和总价。单项有效不代表乘积仍在安全整数范围内；不满足条件时在写入前报告参数错误。此限制只定义本示例，不把大额系统所用的精确定点或任意精度表示限制为 JavaScript `number`。

订单列表的页码和每页条数只接受 JavaScript 安全整数。省略时分别默认为 1 和 20；对合法整数，页码至少为 1，每页条数不大于 0 时取 20、最多取 100。其他输入返回参数错误 `40001`，不会转换成数字再查询。

## 运行验证命令
```bash
tsc -p backend/typescript/test/tsconfig.json --noEmit
node --test backend/typescript/test/tests/order.test.mjs
```
