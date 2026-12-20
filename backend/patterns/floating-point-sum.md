# 科学计算：怎样验收浮点求和

路径基准：规范路径相对规范库根 `<SPEC_ROOT>`；下述示例命令在空白临时目录执行。

只在修改允许近似误差的浮点求和时读本页，例如汇总传感器数据、统计残差。金额、费率和清结算仍按 [业务规则](../../common/rules/business-rule.md) 使用整数或定点数。

## 怎样选

1. 先定绝对或相对误差上限、最大输入范围，以及遇到空输入、NaN、无穷大和溢出要怎样处理。结果接近零时不能只给相对误差。
2. 用真实量级、符号、顺序和数组布局做对照。小型验收用独立的精确参考值。已有实现符合误差要求就保留，不为换算法引入依赖。
3. Python 小规模、精度优先的标量求和，可比较现有实现与 `math.fsum`。`fsum` 也可能因中间值溢出而失败。NumPy 累加 `float32` 时可先试 `dtype=np.float64`；它不能恢复读入时已经丢掉的精度，也不能解决所有大数抵消。改变轴或内存布局后须重新测误差。
4. C/C++ 可比较普通累加与补偿求和。补偿依赖运算顺序，不让允许重排这些运算的编译选项进入该求和目标；用实际交付的编译参数验收。C++ 用 `std::accumulate` 时选择正确类型的初始值；固定累加顺序不等于数值准确，`std::reduce` 也不保证同一求和顺序。

来源：[Python math.fsum](https://docs.python.org/3.12/library/math.html#math.fsum)、[NumPy sum](https://numpy.org/doc/2.3/reference/generated/numpy.sum.html)、[C++ 数值操作](https://eel.is/c++draft/numeric.ops)。

### Python：绝对误差合同只用绝对容差

如果验收线是固定的绝对误差（例如残差与参考值相差不超过 0.125 单位），在确认结果和参考值均为有限数后，用 `math.isclose(actual, expected, rel_tol=0.0, abs_tol=limit)`，其中 `limit` 是约定单位里的非负有限数。默认的相对容差没有给零附近留同样的空间，又可能在大参考值时接受超过固定上限的误差。若合同要求绝对和相对两条限制同时满足，分别检查；`isclose` 使用两种容差中的较大者，不表示两条都通过。同号无穷大也可被它判为接近，因此若合同只接受有限数，要先用 `math.isfinite` 拒绝无效结果，不能把工具返回的接近当作数值有效。

验收实测零附近正负两侧、刚好到上限、超过上限、大参考值、NaN 和无穷大，并区分「有效结果超差」与「无有效结果」。示例容差不能直接套进其他业务；精确金额等不使用近似比对。参见 [Python math.isclose](https://docs.python.org/3.13/library/math.html#math.isclose) 与 [math.isfinite](https://docs.python.org/3.13/library/math.html#math.isfinite)。

## 怎样验收

先让已知错误在同一个验收里失败，再用候选实现重新运行。以下示例用可以精确表示的输入，不依赖系统时钟、随机数或网络。它们只验证各自列出的输入，不代表任意数据都能精确求和。

**Python / 可选 NumPy。** 在临时目录直接运行：

```sh
python3 - <<'PY'
from fractions import Fraction
import math

values = [1e16, 1.0, -1e16] * 2048 + [0.125]
reference = float(sum(map(Fraction, values)))
ordinary = 0.0
for value in values:
    ordinary += value
assert reference == 2048.125 and ordinary != reference
assert math.fsum(values) == reference
assert math.fsum([0.25, -0.5, 0.75]) == 0.5
print("PASS: Python reference and cancellation control")
PY
```

如果项目已经使用 NumPy，可另外运行：

```sh
python3 - <<'PY'
import numpy as np

raw = np.array([16777216.0] + [1.0] * 4096 + [-16777216.0], dtype=np.float32)
matrix = np.zeros((raw.size, 2), dtype=np.float32)
matrix[:, 0] = raw
assert np.sum(raw, dtype=np.float64) == 4096
assert np.sum(matrix, axis=0, dtype=np.float64)[0] == 4096
print("Default float32, contiguous/strided:", np.sum(raw), np.sum(matrix, axis=0)[0])
print("PASS: NumPy wider accumulation on represented inputs")
PY
```

**C。** 保存为 `sum.c`，用 `cc -std=c17 -O2 sum.c -o sum && ./sum`。如果交付编译参数不同，用交付参数重跑。

```c
#include <math.h>

int main(void) {
    const double values[] = {1e16, 1.0, -1e16, 0.125};
    double total = 0.0, correction = 0.0;
    for (unsigned int i = 0; i < sizeof values / sizeof values[0]; ++i) {
        const double x = values[i], next = total + x;
        correction += fabs(total) >= fabs(x) ? (total - next) + x : (x - next) + total;
        total = next;
    }
    return total + correction == 1.125 ? 0 : 1;
}
```

**C++。** 保存为 `sum.cpp`，用 `c++ -std=c++20 -O2 sum.cpp -o sum-cpp && ./sum-cpp`。下面验证初始值类型，同时证明改用 `double` 还不能解决抵消。

```cpp
#include <array>
#include <numeric>

int main() {
    const std::array samples{0.25f, 0.25f, 0.25f, 0.25f};
    const std::array cancellation{-1e16, 1.0, 1e16, 1.0};
    const auto good_type = std::accumulate(samples.begin(), samples.end(), 0.0);
    const auto wrong_type = std::accumulate(samples.begin(), samples.end(), 0);
    const auto plain = std::accumulate(cancellation.begin(), cancellation.end(), 0.0);
    return good_type == 1.0 && wrong_type != 1.0 && plain != 2.0 ? 0 : 1;
}
```
