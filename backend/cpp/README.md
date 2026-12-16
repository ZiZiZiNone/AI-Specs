# C++：在全新构建上验证行为

路径基准：规范路径相对规范库根 `<SPEC_ROOT>` 解析。命令中的业务文件相对业务 Git 根目录解析。

修改 `.cpp`、`.cc`、`.cxx`、`.hpp`、`.hh` 或 `.hxx` 时读本页。用离变更文件最近的 `CMakeLists.txt` 找项目边界。只改纯 C 或其他语言时，不加载本页。单独修改构建配置、纯 C、混合语言和不能明确归属的 `.h` 不在下述自动门禁范围内；按项目自己的构建与测试流程验证，不把手工结果当作本门禁通过。

## 默认做法

把业务逻辑放进可以独立编译的目标，测试可观察的输入、结果和失败边界。不为了接入规范搬迁已有成熟的构建或测试框架。如果项目已经用 CMake + CTest，优先让 CTest 直接启动编译出来的测试目标；目标用 `target_link_libraries` 链接实际业务静态库。只有 `add_dependencies` 只能保证构建顺序，不能证明测试链接了业务库。把受影响的头文件显式归入编译目标，例如用 `target_sources(FILE_SET HEADERS)`。

只在修改近似数值汇总时，参考 [浮点求和验收](../patterns/floating-point-sum.md)。

## 怎样确认

下面的门禁仅适用于明确授权执行的 Linux Git 项目，使用 CMake 3.31 系列已核实的接口、Unix Makefiles、Debug 和直接运行的 CTest 可执行文件。它不用旧的构建目录。收录源码与测试的项目应能从 Git 工作区输入离线配置和构建。不验证任意包装脚本、共享库或间接链接；这些项目使用自己的完整验收，并说明本自动门禁未覆盖。

在业务 Git 根目录运行下列命令。把 `/path/to/spec` 换成规范库绝对路径，把 `Orders` 和示例文件换成本轮实际项目目录和该项目全部命中的变更文件；项目就是 Git 根目录时写 `--project .`。

```sh
python3 /path/to/spec/hooks/cpp_verify.py --root "$PWD" --project Orders Orders/order.cpp Orders/order.hpp
```

通过条件：新构建成功；变更文件能唯一归属到被测试直接执行或静态链接的目标；发现的测试全部实际运行并成功；输出一条和当前工作区内容对应的 `CPP-RECEIPT`。缺 CMake、CTest、编译器或 Make，无用例、跳过、只跑无关目标、使用旧构建，以及工作区内容变化，都不能算通过。目标归属与链接证据不等于每条业务分支都被测到；业务断言必须能让已知错误失败。

工具接口：[CMake File API](https://cmake.org/cmake/help/v3.31/manual/cmake-file-api.7.html)、[CTest 命令](https://cmake.org/cmake/help/v3.31/manual/ctest.1.html)。
