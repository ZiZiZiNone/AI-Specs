# Rust 目录结构与 Trait 依赖倒置（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 使用 `api` / `service` / `repo` / `domain` 模块清晰分层；Service 通过泛型或 `Arc<dyn OrderRepo + Send + Sync>` 注入仓储 Trait，杜绝全局 `OnceLock` 隐藏可变状态。

## 文件路径保留原类型，不经显示文本还原

枚举后还要打开、去重或按原路径查找文件时，保持 `Path`、`PathBuf` 或 `OsStr`，例如直接把 `entry.path()` 传给 `fs::read`。不要把 `to_string_lossy()` 的文本再用作路径或标识：不能表示为 UTF-8 的部分会替换，两个不同文件可能显示一样，甚至误打开恰好含替换字符的另一文件。面向人展示可以用有损文本，但找回原文件仍用原路径。如果输出格式只接受 UTF-8 且需精确还原，明确拒绝不可表示的名字或按合同用可逆编码，不静默替换。

在实际目标系统的文件入口验收普通名、Unicode 名、空目录。在允许非 UTF-8 名称的平台，另测两个有损显示相同的不同文件，以及一个真的含替换字符的文件；核对内容、数量和是否错开文件。参见 [Rust Path.to_string_lossy](https://doc.rust-lang.org/std/path/struct.Path.html#method.to_string_lossy)。

## 检查清单
- [ ] 生产路径零 `.unwrap()` / `.expect()`，零 `unsafe`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
