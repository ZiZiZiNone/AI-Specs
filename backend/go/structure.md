# Go 项目目录结构规范（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 标准分层布局

```text
cmd/server/           # 启动装配与依赖注入（唯一组装层）
api/                  # 对外请求/响应 DTO（带 json tag，不含业务逻辑）
internal/
├── controller/       # 薄入口：解析、读 Actor、调 service、映射信封
├── service/          # 服务抽象接口契约
├── logic/            # 核心业务规则、事务编排、细粒度鉴权（脱离宿主可测）
├── dao/              # 仓储接口与参数化存储实现
└── model/            # 领域实体、哨兵错误、过滤器
```

## 依赖方向红线
- 严格单向：`controller → service/logic → dao/model`，`internal/` 防止外部项目耦合内部实现；`dao` 绝不反向依赖 `logic` 或 `api`。

## JSON 列表：空数组不是 null，也不是字段缺失

当接口承诺列表字段必定返回 JSON 数组时，在组装响应时把 nil 切片映射成非 nil 的空切片，不必为此改变仓储内部的数据表示。Go 标准库 `encoding/json`（v1）默认把 nil 切片编码为 `null`，把非 nil 的空切片编码为 `[]`；列表字段加 `omitempty` 会省略两种空值，不能用它实现“字段一定存在且为空数组”。这里说的是普通列表切片；`[]byte` 不按普通数组编码，自定义序列化也要按实际项目验收。

如果接口允许省略字段或用 `null` 表示其他状态，就保留该契约，不一律转换。验收从真实响应入口读取 JSON，分别检查 nil 输入、非 nil 空切片和有数据三种情况。不能只断言 Go 中 `len(items) == 0`。见 [Go encoding/json.Marshal](https://pkg.go.dev/encoding/json#Marshal)。

## 检查清单

- [ ] 依赖装配集中在 `cmd/`，业务包无 `init()` 隐式连接数据库
- [ ] 依赖方向单向无环，可运行示范见 `backend/go/test/`

- 核心红线：controller 只做参数绑定、调 service、写响应，无业务分支。dao 封装全部 SQL，logic 不直接操作数据库连接，不拼 SQL 字符串。
