# 命令 Shell

路径基准为规范库根 <SPEC_ROOT>。见 `README.md`「路径基准」。

- 按环境声明的实际 Shell 写命令。PowerShell 5.1 用 `$env:VAR`，分步判断 `$LASTEXITCODE`。Git Bash 用 `$VAR`，用 `pipefail` 或 `${PIPESTATUS[0]}` 检查管道。
- PowerShell 5.1 的 `-Encoding UTF8` 会写 BOM。保留原编码和行尾，优先文件编辑工具。统计 `Select-String -SimpleMatch` 的命中行数用 `.Count`。
- Git Bash 用 `/c/...` 路径，文件工具用 Windows 原生路径。原生命令的斜杠选项需要时仅为该命令设 `MSYS_NO_PATHCONV=1`。遇 GBK 只转换对应输出。
- Windows 专有操作才切 PowerShell。删除优先可恢复操作，先确认实际目标。
