# C++：在全新构建上验证行为

路径基准：规范路径相对规范库根 `<SPEC_ROOT>` 解析。命令中的业务文件相对业务 Git 根目录解析。

修改 `.cpp`、`.cc`、`.cxx`、`.hpp`、`.hh` 或 `.hxx` 时读本页。用离变更文件最近的 `CMakeLists.txt` 找项目边界。只改纯 C 或其他语言时，不加载本页。单独修改构建配置、纯 C、混合语言和不能明确归属的 `.h` 不在下述自动门禁范围内；按项目自己的构建与测试流程验证，不把手工结果当作本门禁通过。

## 默认做法

把业务逻辑放进可以独立编译的目标，测试可观察的输入、结果和失败边界。不为了接入规范搬迁已有成熟的构建或测试框架。如果项目已经用 CMake + CTest，优先让 CTest 直接启动编译出来的测试目标；目标用 `target_link_libraries` 链接实际业务静态库。只有 `add_dependencies` 只能保证构建顺序，不能证明测试链接了业务库。把受影响的头文件显式归入编译目标，例如用 `target_sources(FILE_SET HEADERS)`。

只在修改近似数值汇总时，参考 [浮点求和验收](../patterns/floating-point-sum.md)。

## 文本交给延迟任务前先确定谁拥有它

函数立即读取，且原文本在读取期间有效、不变时，可以用 `std::string_view`。把它按值传入队列或捕获到回调里，只复制视图，不复制字符：原缓冲区仍有效但被下一次输入改写时，任务也会读到新内容。

若任务需要保留提交当时的文本，在原文本还有效时复制到任务拥有的 `std::string`；若调用方已经独占一个字符串且不再需要原值，可以移动所有权。只有能够保证拥有者活到最后一次读取，且读到的字符在需要稳定的期间不被改写时，才让延迟任务保留视图。验收时先提交任务，再复用输入缓冲区，确认任务读到原文本；另测即时读取仍正确。不要通过实际读取已释放对象来证明问题。参见 [C++ string_view](https://eel.is/c++draft/string.view.template)。

## 查键时区分缺失与默认值

只读查询 `std::map` 或 `std::unordered_map` 时，用 `find` 同时判断键是否存在并读取值；只查存在性且目标是 C++20 及以上时可用 `contains`。不要用 `operator[]` 查询可能缺失的键：它会插入缺失项，映射到整数时得到 0，无法再区分「没有记录」和「记录值为 0」。只有确实需要在缺失时插入默认值，才用下标做这一步。

优先让只读函数接收 const 容器引用，返回能区分缺失与有效值的结果。验收连续查询同一缺失键，确认仍然缺失、容器条目数与已有值不变；另测合法零值、非零值和明确插入后的读取。参考 [C++ map 元素访问](https://eel.is/c++draft/map.access) 与 [unordered_map 元素访问](https://eel.is/c++draft/unord.map.elem)。

### 有序列表查找要确认插入点真的匹配

`lower_bound` 返回第一个不排在查询键之前的位置，不代表找到了该键。有序向量里只有编号 10 和 30 时，查 20 可能指向 30。需要返回真实记录时，先判断迭代器不是末尾，再按排序所用的键及等价关系核对它。例如按整数编号升序排序，用 C++20 的 `std::ranges::lower_bound(rows, id, {}, &Row::id)` 找位置，并检查 `it != rows.end() && it->id == id`。自定义比较器按其排序等价性判断，不假定对象的 `==` 与之相同。

保持数据按同一规则排序。只需要判断存在时可以用 `binary_search`；同键有多条且要读全时用 `equal_range`，不把第一条当成唯一记录。验收覆盖空列表、首末两侧缺失、有效键之间的缺失、合法零值和允许的重复键。参见 [C++ lower_bound](https://eel.is/c++draft/lower.bound)。

## 可选布尔值要区分未提供与显式关闭

C++17 起，`std::optional<bool>` 可以表示未提供、`false`、`true`。用 `if (setting)` 或 `setting.has_value()` 判断的是**是否提供**，不是是否开启；装着 `false` 时也会进入分支。

如果缺失代表继承已有值，用 `setting.value_or(current)`，显式 `false` 会覆盖原先的 `true`。如果缺失需要保留成单独结果或记录为「未修改」，先用 `has_value()` 分流，只在确认有值后读取 `*setting`。接口只有开、关两种状态且不会区分遗漏时，直接使用 `bool`。

用实际设置入口分别提交未提供、`false` 和 `true`，重新读回结果；至少验证原先开启时能显式关闭、原先关闭时能显式开启、遗漏时两种原状态均不改变。参见 [C++ optional 的观察接口](https://eel.is/c++draft/optional.observe)。

## 并列项需保留原顺序时使用稳定排序

如果报表按优先级排序，同时要求同优先级保留到达顺序，用 `std::stable_sort(rows.begin(), rows.end(), byPriority)`；`byPriority` 只按优先级做严格比较，不用 `<=`。比较器认为两项等价是指两个方向比较都返回 false，不要求整条记录相同。`std::sort` 不保证保留等价项的相对顺序，小样本恰好没变不能作为验收。

稳定排序保留的是本次收到的顺序，不会给原本无序的来源增加跨次一致性。若合同指定并列时按登记序号等独立字段排列，把它写进排序键；不要求保留原顺序时不强制使用稳定排序。走实际列表或导出入口比较整列记录的顺序，覆盖较多并列项、不同优先级交错、无并列、空及单项。参见 [C++ stable_sort](https://eel.is/c++draft/stable.sort) 与 [稳定性定义](https://eel.is/c++draft/algorithm.stable)。

## 按条件删除 vector 元素

当任务要求缩短 `std::vector` 时，只调用 `std::remove_if` 不够。它把保留项移到前段并返回新的逻辑末尾，不改变容器大小，也不能把返回位置之后的元素当成删除结果读取。只需要处理保留区间、不要求改动大小时，可以使用这个区间，不必擦除；前提是允许原容器内容被重排。

在 C++20 及以上，优先用 `std::erase_if(items, predicate)`，需要时用其返回值取得删除数量。旧标准用 `items.erase(std::remove_if(items.begin(), items.end(), predicate), items.end())`。验收要从调用方读取容器大小和完整保留内容，覆盖全部删除、全部保留、空容器及混合输入；若业务使用删除数量，再检查返回数量。见 [C++ remove_if](https://eel.is/c++draft/alg.remove) 和 [vector 非成员擦除](https://eel.is/c++draft/vector.erasure)。

## 比较有符号与无符号计数

如果两个整数表示同一量纲，且必须按数学大小比较，不直接混用有符号和无符号类型的比较运算符。某些类型组合会把负数转换成很大的无符号数。例如 `std::int64_t{-1} < std::uint64_t{0}` 不会得到所需的数学结果。

C++20 及以上用 `<utility>` 的 `std::cmp_less(actual, minimum)` 或与合同匹配的比较函数。旧标准先处理有符号值为负的分支，再把非负值转成它对应的无符号类型后比较，避免把大上限强转成可能装不下的有符号类型。如果负值本身非法，在入口拒绝，不能只靠比较实现校验。

走实际调用入口验收负数、零、恰好相等、阈值两侧，以及超出有符号范围的无符号上限。参见 [C++ 整数比较函数](https://eel.is/c++draft/utility.intcmp) 和 [常规算术转换](https://eel.is/c++draft/expr.arith.conv)。

## 文本整数要验证整个字段和目标类型范围

当 C++17 及以上的输入是有界字符序列，且格式允许可选负号后接 ASCII 十进制数字、不允许周围空白或正号时，先拒绝空字段，再用 `std::from_chars(first, last, value, 10)` 解析为目标整数类型的临时变量。必须同时满足 `ec == std::errc{}` 与 `ptr == last` 才发布结果；前者排除无数字与越界，后者排除部分解析。再按合同检查业务上界或前导零等额外要求。仅调用 `std::stoi` 并用返回值判断，会放过合法数字后面的字符，还会接收开头空白和正号。

有界视图直接传真实区间终点，不按 NUL 寻找边界。如果合同明确接受空白或正号，先按格式处理这些字符，再解析剩余区间，不把其余非法前缀或后缀顺便丢掉。用实际字段入口测合法零、负数、类型两端、越界、只有符号、尾随字符，以及字段来自较长记录的切片。若接口不允许内嵌 NUL，也要单独验证；任何失败都不能覆盖旧结果。参见 [C++ from_chars](https://eel.is/c++draft/charconv.from.chars) 与 [字符串数值转换](https://eel.is/c++draft/string.conversions)。

## 怎样确认

下面的门禁仅适用于明确授权执行的 Linux Git 项目，使用 CMake 3.31 系列已核实的接口、Unix Makefiles、Debug 和直接运行的 CTest 可执行文件。它不用旧的构建目录。收录源码与测试的项目应能从 Git 工作区输入离线配置和构建。不验证任意包装脚本、共享库或间接链接；这些项目使用自己的完整验收，并说明本自动门禁未覆盖。

在业务 Git 根目录运行下列命令。把 `/path/to/spec` 换成规范库绝对路径，把 `Orders` 和示例文件换成本轮实际项目目录和该项目全部命中的变更文件；项目就是 Git 根目录时写 `--project .`。

```sh
python3 /path/to/spec/hooks/cpp_verify.py --root "$PWD" --project Orders Orders/order.cpp Orders/order.hpp
```

通过条件：新构建成功；变更文件能唯一归属到被测试直接执行或静态链接的目标；发现的测试全部实际运行并成功；输出一条和当前工作区内容对应的 `CPP-RECEIPT`。缺 CMake、CTest、编译器或 Make，无用例、跳过、只跑无关目标、使用旧构建，以及工作区内容变化，都不能算通过。目标归属与链接证据不等于每条业务分支都被测到；业务断言必须能让已知错误失败。

工具接口：[CMake File API](https://cmake.org/cmake/help/v3.31/manual/cmake-file-api.7.html)、[CTest 命令](https://cmake.org/cmake/help/v3.31/manual/ctest.1.html)。
