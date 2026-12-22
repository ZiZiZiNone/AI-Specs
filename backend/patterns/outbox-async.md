# 异步消息、Transactional Outbox 与 Webhook 模式

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 1. Transactional Outbox（本地消息表）
需要“数据库状态变更 + 发送异步事件/消息”保持最终一致时，禁止在 DB 事务内直接发 MQ（事务回滚无法撤回消息，且发 MQ 慢会拉长锁持有时间），也禁止先提交 DB 再裸发 MQ（进程崩溃会丢消息）。
标准做法：
1. 在同一业务 DB 事务中，写入业务表 + 写入 `outbox_events` 表（含 `event_id`、`aggregate_id`、`payload`、`status=PENDING`）；
2. 独立的中继进程（Relay Worker）或 CDC（Debezium）轮询/监听 `outbox_events` 投递至 MQ，投递成功后标记 `PUBLISHED`；多实例轮询 PostgreSQL/MySQL 时优先使用 `SELECT ... FOR UPDATE SKIP LOCKED` 认领待投递批次，降低锁争用与重复派发（消费端仍须保持幂等）；
3. 定期清理已发布历史记录。

## 2. 消费端幂等与死信队列（DLQ）
- 分布式消息默认按**至少一次（At-Least-Once）**投递设计，消费端必须基于 `event_id` 做去重表或业务状态机前置条件校验，保证重复消费无副作用。
- 消费失败按指数退避有限重试（如 3–5 次），仍失败或属不可恢复毒丸消息（格式错误）须转入**死信队列（DLQ）**并触发告警，严禁无限重试阻塞分区。

## 3. 外部 Webhook 接入安全
- 必须对**原始未解析请求体字节流（raw body）**计算签名（HMAC-SHA256，使用**常量时间比较** `hmac.Equal` / `hash_equals` 防时序攻击），严禁对反序列化再重序列化的 JSON 验签（空白符或键顺序差异会导致验签失真）。
- 必须校验时间戳窗口（如 ±5 分钟）并记录事件唯一 ID 去重，防止重放攻击；**先持久化事件与去重记录（或可靠入队）确认成功后**，再快速返回 `200` 交由异步消费者处理，避免先回 `200` 后进程崩溃丢事件。

## 检查清单

- [ ] 跨 DB 与 MQ 的关键事件采用 Transactional Outbox 或事务提交后可靠补偿，多 Relay 轮询采用 `SELECT ... FOR UPDATE SKIP LOCKED`
- [ ] 消费端支持重复投递幂等，且配置最大重试次数与死信队列（DLQ）
- [ ] Webhook 基于 raw body 常量时间验签，具备时间戳窗口、事件 ID 防重放，且 persist-before-`200`
