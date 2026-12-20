# 命令 Shell

路径基准为规范库根 <SPEC_ROOT>。见 `README.md`「路径基准」。

按实际运行的 Shell 写命令；不要把某种 Shell 的选项当作所有环境都支持。

## Windows

- PowerShell 5.1 用 `$env:VAR`，需要判定结果的外部命令分步执行，每步结束后立即检查 `$LASTEXITCODE`。Git Bash 用 `$VAR`。
- PowerShell 5.1 的 `-Encoding UTF8` 会写 BOM。保留原编码和行尾，优先文件编辑工具。统计 `Select-String -SimpleMatch` 的命中行数用 `.Count`。
- Git Bash 用 `/c/...` 路径，文件工具用 Windows 原生路径。原生命令的斜杠选项需要时仅为该命令设 `MSYS_NO_PATHCONV=1`。遇 GBK 只转换对应输出。
- Windows 专有操作才切 PowerShell。删除优先可恢复操作，先确认实际目标。

## 检查整条管道

- 所有阶段都必须成功时，在确认支持的 Shell 启用 `pipefail`，再检查管道退出状态。Bash 需要定位失败阶段时，在下一条命令中把完整的 `PIPESTATUS` 保存到数组。只读第一个元素会漏掉中间或最后阶段的失败。[Bash 管道手册](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html)
- 如果目标 Shell 不支持或不能确认支持 `pipefail`，拆成单独的命令，每步成功才继续。仅有 `set -e` 不能证明管道每个阶段都成功。

如果循环结束后还要使用循环内更新的计数或状态，不要把循环接在管道右侧。Bash 默认设置和 dash 会在子 Shell 中执行管道里的循环，外层变量不会更新。输入已经是普通文件时，用 `while …; do …; done < "$file"` 让循环在当前 Shell 中执行。不要依赖 Bash 的 `lastpipe` 设置来保证跨 Shell 行为。

输入来自命令、且命令失败后不能处理部分结果时，先把命令输出写入临时文件并检查退出状态，成功后再重定向给循环；处理完清理临时文件。只把管道改成进程替换并不能让循环取得生产命令的退出状态。验收检查循环结束后的状态，分别覆盖空输入、多条输入及生产命令写出部分内容后失败。参见 [Bash 管道手册](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html)。

## 函数需要自己传递失败

不要把 `set -e` 当作函数的错误处理。实测 Bash 和 dash 中，当函数用于 `if 函数; then …` 或 `函数 || …` 时，函数内部的失败命令可能不会中止后续命令；若最后一步成功，调用方还会收到成功状态。

对每个必要步骤直接传递失败，不让发布步骤在校验或构建失败后运行。例如：

```sh
prepare_and_publish() {
  validate || return "$?"
  build || return "$?"
  publish
}
```

验收用调用方实际采用的写法运行整个函数，分别让每个必要步骤失败；核对退出码非零且未进入发布，再测完整成功路径。见 [Bash 手册：The Set Builtin](https://www.gnu.org/software/bash/manual/bash.pdf#page=81)。

如果后续步骤依赖命令替换的结果，将声明、赋值、导出分开检查。Bash 和 dash 中，`local value="$(load)"`、`export value="$(load)"` 返回的是内建命令的状态，可能把 `load` 的失败当作成功。在函数里先声明（仅在支持 `local` 的 Shell 中），再单独赋值：

```sh
local value || return "$?"
value="$(load)" || return "$?"
```

需要传给子进程时，等赋值成功后再执行 `export value`，并检查导出状态。用实际调用入口验收成功的空输出、正常值、无输出失败及输出部分内容后失败；失败时旧结果应不变。参见 [Bash 简单命令的退出状态](https://www.gnu.org/software/bash/manual/bash.pdf#page=48)。

### 切换工作目录失败就停止，不在原目录继续

如果相对路径必须从指定项目目录解析，让切目录失败直接阻止后续命令。只想让本组命令切目录时，用子 Shell：

```sh
(
  cd "$project_dir" || exit "$?"
  build_project
)
```

`project_dir` 这里是已按合同获准的绝对目录；调用方继续检查整组退出状态。不要先执行 `cd "$project_dir"` 再默认后续步骤一定在目标目录，尤其不要只靠 `set -e`。若 shell 或任务工具可以直接为整组设置工作目录，也可用它并检查启动失败。验收在原目录放一份同名文件，确认目标缺失、是普通文件或无法进入时都不会读写原目录；成功时检查读取的是目标文件，以及子 Shell 结束后调用方目录不变。参见 [POSIX cd](https://pubs.opengroup.org/onlinepubs/9799919799/utilities/cd.html)。

## 并行步骤逐个检查退出状态

把必需步骤放到后台时，紧接每次 `&` 保存 `$!`。Bash 和 dash 的无参数 `wait` 不会把子任务失败当作自己的退出状态；`wait "$first" "$second"` 只返回最后一个参数对应的状态，也可能掩盖前一步失败。需要所有步骤成功时，在启动它们的同一个 Shell 中逐个等待：

```sh
prepare_catalog &
catalog_pid=$!
prepare_index &
index_pid=$!

status=0
for pid in "$catalog_pid" "$index_pid"; do
  if wait "$pid"; then
    :
  else
    step_status=$?
    [ "$status" -ne 0 ] || status=$step_status
  fi
done
[ "$status" -eq 0 ] || exit "$status"
publish
```

只在两步独立、都不直接发布成品时并行启动。一个失败后仍回收其他已启动的任务；示例按等待顺序保留首个失败状态，不是假定失败会自动取消其他任务。验收分别让前一步、后一步、两步都失败，核对返回非零且旧成品不变，最后测全成功。参见 [Bash wait 手册](https://www.gnu.org/software/bash/manual/html_node/Job-Control-Builtins.html#index-wait)。

## 逐行读取允许缺少末尾换行的文件

如果导入格式接受最后一行不以换行结束，普通的 `while read` 可能丢掉已读到的最后一条：遇到 EOF 时 `read` 返回非零，即使变量里已有文本。对小型、普通的文本文件，可用：

```sh
while IFS= read -r line || [ -n "$line" ]; do
  printf '%s\n' "$line"
done < "$input_file"
```

`IFS=` 保留首尾空白，`-r` 保留反斜杠；这里的示例按行输出，给最后一行补换行，不是字节保真复制。若合同要求末尾换行，缺失应报格式错误，不用此写法宽容接受。不要把循环结束当成读盘无故障的证明；需要可靠区分结束与读错误时，改用能分别报告两者的读取工具。

验收用真实文件，分别测有无末尾换行、空文件、空白行和含反斜杠的行。参考 [Bash 手册：read](https://www.gnu.org/software/bash/manual/html_node/Bash-Builtins.html#index-read)。

## 通配符没有匹配项时不要处理原样模式

Bash 默认设置和 dash 中，没有匹配的 `*.md` 会作为原样路径进入循环。只处理目录中当前的普通文件时，把目录部分和每次使用的路径加引号，通配符本身不加引号，并在调用处理前检查文件类型：

```sh
for file in "$dir"/*.md; do
  [ -f "$file" ] || continue
  process_file "$file" || exit "$?"
done
```

这段用于已确认的输入目录，按 `-f` 判定普通文件（包括指向普通文件的符号链接）；不递归，默认不匹配隐藏文件，也不把未找到匹配当成目录检查通过。专用 Bash 脚本若需要让无匹配展开成零个路径，可在子 Shell 中启用 `nullglob`，不要把选项带进外层或拿到 dash 使用。验收实测空目录、同名后缀的子目录、文件名含空格或换行，核对处理函数收到的确切路径。参见 [GNU Bash：文件名展开](https://www.gnu.org/software/bash/manual/html_node/Filename-Expansion.html)。

若合同明确要求同时枚举这个目录中的普通文件和以点开头的普通文件，不能只用 `*`。Bash 与 dash 共用脚本可在同一循环中列出互不重叠的模式，例如：

```sh
for file in "$dir"/[!.]* "$dir"/.[!.]* "$dir"/..?*; do
  [ -f "$file" ] || continue
  process_file "$file" || exit "$?"
done
```

三个模式分别覆盖非点开头、一个点后接非点、两个点后仍有字符；不会纳入目录项 `.` 或 `..`。仍保留上面的目录前提和文件类型约定。不要求纳入隐藏文件时，不扩大范围。若需要跨模式排序或递归，另按合同明确顺序与范围，不假设这个循环是全局排序。验收核对实际传入的路径及次数，覆盖仅隐藏文件、混合文件、空目录和带空格或换行的文件名。

## 递归查找的路径直接作为参数传递

需要把递归找到的文件交给支持多路径的命令时，用 `find "$root" -type f -name '*.data' -exec process_files {} +`，其中 `root` 是已确认的绝对目录，`process_files` 是接受多个路径并能报告失败的命令。不要用 `for path in $(find ...)`：空格与换行会分裂路径，通配字符还可能再次展开。用 `{} +` 直接传参，路径不会按文本行重拆，没有匹配时不会调用处理命令。

把 `find` 的退出状态也交给上层处理：用 `{} +` 时，任何一次批量命令非零都会使 `find` 最终非零；这不保证遇到首个错误就停止或回滚。逐个执行的 `{} \;` 会把命令状态作为匹配表达式的真假，不能依赖它让 `find` 报出子命令失败。旧工具只接收一个路径时，使用正确遍历所有位置参数、主动报告任一失败的包装命令；若合同要求全批成功才发布，另设暂存和发布边界。

验收空目录、嵌套目录、文件名含空格或换行、找不到根目录以及处理命令失败；核对接收到的完整路径和上层退出状态。参见 [GNU find 手册（Actions）](https://man7.org/linux/man-pages/man1/find.1.html#ACTIONS)。

## 匹配不到不是读取失败

如果脚本必须区分「有匹配」「无匹配」和「扫描失败」，用非静默模式运行 `grep`，必要时仅重定向标准输出。GNU grep 的退出码 0 表示选中匹配行，1 表示无匹配，2 表示错误；按目标工具版本核实错误码。不能把非零统一当无匹配。要求整个输入集都能读完时，不用 `-q`：遇到匹配后可能提前成功并掩盖其他输入错误。

例如用 GNU grep 检查已确认非空的普通文本文件列表，且不需要匹配正文：`grep -F -e "$marker" "$@" >/dev/null`。调用方在 `if` 的失败分支立即保存退出码；1 走正常的无匹配路径，其他非零传递错误，不发布不完整结果。文件列表为空时按契约直接处理，不让 `grep` 改为读标准输入。验收覆盖匹配、无匹配、空文件、文件不存在以及前一个文件已匹配但后一个不可读。仅当找到任意匹配就够、允许不扫描后续输入时，才用提前退出的查找。参见 [GNU grep 退出状态](https://www.gnu.org/s/grep/manual/grep.pdf#page=15)。

## 包装脚本逐个转发原始参数

Bash 或 POSIX Shell 写命令包装器、需要把调用方参数原样传给目标程序时，用 `target "$@"`，不要写成未加引号的 `target $@`，也不要用 `target "$*"`。未加引号的展开会重新分词并可能展开通配符；加引号的 `"$*"` 会把参数合成一个字符串。只有目标明确需要拼成一段文本时，才按目标契约拼接。

验收直接运行包装器，在目标进程内检查参数数量和每项内容，覆盖无参数、一个空参数、含空格或换行的参数、字面通配符与多个参数；若包装器约定传递退出状态，另核对目标程序返回非零时的结果。参见 [Bash 特殊参数](https://www.gnu.org/software/bash/manual/html_node/Special-Parameters.html)。

## 只有变量没设置时才使用默认值

环境变量允许空字符串表示「明确关闭或留空」时，用无冒号的参数展开。例如 `header="${REPORT_HEADER-Summary}"`：未设置才取 `Summary`，显式设为空则保留空字符串。带冒号的 `${REPORT_HEADER:-Summary}` 会在未设置或为空时都取默认值；只有两种情况按合同等价时才用它。非空的 `0`、空格和其他原值都照常保留；契约不允许空值时，按契约给出错误，不默默替换。

在实际脚本打开 `set -u` 时也分别测未设置、显式空、`0` 及含空格的合法值。验证用户拿到的配置或文件内容，不仅看退出状态。参见 [Bash 参数展开](https://www.gnu.org/software/bash/manual/html_node/Shell-Parameter-Expansion.html)。

## 机器读取的输出与诊断分开

命令承诺机器可读结果（例如 `--json`）时，标准输出只写该模式约定的数据，进度、日志与人读诊断写到标准错误，或按选项关闭。失败按契约返回非零状态，不把失败前的片段作为成功结果发布；如果合同明确提供结构化错误输出，也要保留退出码语义。调用方分别捕获两个流，检查退出状态，再按合同解析输出，不把两个流合并后当作数据。

用实际调用程序验收正常结果、空结果和失败；确认有诊断输出时，标准输出仍可按约定解析，失败不会被误认成成功。不要只看终端中两个流混排后的文字。

### Git 文件名输出给程序时用 NUL 分隔

从项目根读取暂存区中的改动路径并交给校验程序时，用 `git diff --cached --name-only -z`，先检查 Git 成功，再按 NUL 分隔字段；空输出表示没有路径。不用换行拆分、去除路径两端空白或处理供人看的引号转义。若检查的是未暂存改动，应按该范围另取，不能把暂存区列表当成整个工作区。要验收将要提交的内容，也要从暂存区取内容，或证明工作区与暂存区对应文件一致。需要同时消费重命名前后路径或状态的工具，要按 `--name-status -z` 等所选格式解析全部字段，不套用单路径列表解析。

用实际 Git 入口验收空列表、普通路径、Unicode、空格、制表符、换行和字面引号，核对完整路径和数量；Git 失败不能当成「无改动」。参见 [Git diff 的 -z](https://git-scm.com/docs/git-diff#Documentation/git-diff.txt--z)。

## 合并人读日志时先重定向标准输出

只有需要把同一命令的两路输出统一写入人读日志时，才用 `command > "$log" 2>&1`：先把标准输出指向日志，再让标准错误使用同一去处。重定向从左到右；`command 2>&1 > "$log"` 会让标准错误继续使用原先的标准输出去处。需要追加时把 `>` 换为 `>>`，顺序不变。机器读取的输出仍按上一节分别捕获。

走实际命令入口核对日志和外层捕获的输出，至少覆盖同时输出两路、只输出诊断、命令失败和日志目标打不开；合并日志不会把非零退出变成成功。参见 [GNU Bash 手册：重定向](https://www.gnu.org/software/bash/manual/bash.pdf#page=44)。

## 字节保真输出不经过 Shell 变量

当合同要求输出与源数据逐字节一致时，直接重定向命令标准输出到文件，或用能够传递原始字节的管道。不要先用 `payload=$(producer)` 再打印变量：命令替换会去掉末尾的所有换行，Shell 变量也不是存储 NUL 的容器。给变量加引号或再补一个换行不能恢复原始内容。仅在输出确实是短文本值、合同允许去掉末尾换行时，才使用命令替换。

若输出是要替换的成品，按下一节先重定向到目标文件系统上的临时文件，检查生产命令退出状态再发布；不能为了字节保真直接覆盖旧文件。用真实入口逐字节核对空输出、无末尾换行、一条和多条末尾换行、允许的 NUL；另确认生产命令失败时旧成品不变。参见 [GNU Bash 命令替换](https://www.gnu.org/software/bash/manual/bash.pdf#page=42)。

如果数据已经是合法的 Shell 文本变量，且输出契约要求按原样打印该值后附加一个换行，用 `printf '%s\n' "$value"`；不附加换行时用 `printf '%s' "$value"`。不要用 `echo "$value"`：加引号只保护参数边界，不能阻止 `echo` 把 `-n` 当成选项，或在某些 Shell 中解释反斜杠。让格式串保持常量，把值作为参数，不要把值本身作为格式。通过实际脚本输出核对空值、以连字符开头、百分号、反斜杠和含换行文本。参见 [GNU Coreutils echo：变量内容的可移植输出](https://www.gnu.org/software/coreutils/manual/html_node/echo-invocation.html)。

## 发布文件

如果读取者不能看到半成品，先把结果写到目标所在文件系统的临时文件。确认所有步骤成功、文件内容和权限符合要求后，再用原子重命名替换目标。不支持原子替换时报告失败，不回退为复制覆盖。使用支持相应选项的 GNU `mv` 时，可用 `mv --no-copy -T -- "$temp" "$target"` 拒绝复制回退并把目标当作文件路径。[GNU mv 手册](https://www.gnu.org/software/coreutils/manual/html_node/mv-invocation.html)

验收要分别制造上游和下游失败，检查退出码非零、旧文件内容不变；首次发布失败时目标文件应仍不存在。成功时，从目标路径重新打开文件，确认是完整的新内容。
