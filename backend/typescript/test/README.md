# TypeScript / Node.js 后端最小可运行参考切片（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

示例订单只接受正安全整数的件数、分单位单价和总价。单项有效不代表乘积仍在安全整数范围内；不满足条件时在写入前报告参数错误。此限制只定义本示例，不把大额系统所用的精确定点或任意精度表示限制为 JavaScript `number`。

## 运行验证命令
```bash
tsc -p backend/typescript/test/tsconfig.json --noEmit
node --test backend/typescript/test/tests/order.test.mjs
```
