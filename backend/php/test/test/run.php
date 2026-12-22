<?php
declare(strict_types=1);

require_once __DIR__ . '/../src/Exceptions.php';
require_once __DIR__ . '/../src/TransactionManagerInterface.php';
require_once __DIR__ . '/../src/OrderInput.php';
require_once __DIR__ . '/../src/ListOrdersQuery.php';
require_once __DIR__ . '/../src/OrderResult.php';
require_once __DIR__ . '/../src/OrderRepositoryInterface.php';
require_once __DIR__ . '/../src/MemoryOrderRepository.php';
require_once __DIR__ . '/../src/TransactionManager.php';
require_once __DIR__ . '/../src/OrderService.php';
require_once __DIR__ . '/../src/OrderController.php';

use App\ConflictException;
use App\InvalidInputException;
use App\MemoryOrderRepository;
use App\NestedTransactionException;
use App\OrderController;
use App\OrderService;
use App\TransactionManager;

final class TestRunner
{
    private int $passed = 0;
    private int $failed = 0;

    public function assertTrue(bool $cond, string $msg): void
    {
        if ($cond) {
            $this->passed++;
        } else {
            $this->failed++;
            fwrite(STDERR, "FAIL: {$msg}\n");
        }
    }

    public function summary(): int
    {
        echo "PHP tests passed={$this->passed} failed={$this->failed}\n";
        return $this->failed === 0 ? 0 : 1;
    }
}

$runner = new TestRunner();
$now = 1763884800;
$repo = new MemoryOrderRepository();
$tx = new TransactionManager($repo);
$service = new OrderService($repo, $tx, static function () use (&$now): int { return $now; });
$controller = new OrderController($service);

// 1. 复合作用域幂等键隔离（不同用户同键均成功）
$o1 = $controller->create([
    'userId' => 'u1', 'itemId' => 'sku-1', 'quantity' => 2, 'unitPriceCents' => 500, 'idempotencyKey' => 'k1',
]);
$o2 = $controller->create([
    'userId' => 'u2', 'itemId' => 'sku-1', 'quantity' => 1, 'unitPriceCents' => 500, 'idempotencyKey' => 'k1',
]);
$runner->assertTrue($o1->id !== $o2->id, 'different users with same key must be isolated');

// 2. 同用户同键同载荷重放返回原结果
$o1Replay = $controller->create([
    'userId' => 'u1', 'itemId' => 'sku-1', 'quantity' => 2, 'unitPriceCents' => 500, 'idempotencyKey' => 'k1',
]);
$runner->assertTrue($o1Replay->id === $o1->id, 'same user same payload replays original order');

// 3. 同用户同键异载荷（含 couponCode）抛 ConflictException 且带错误码 40901
$caughtConflict = false;
try {
    $controller->create([
        'userId' => 'u1', 'itemId' => 'sku-1', 'quantity' => 2, 'unitPriceCents' => 500, 'couponCode' => 'VIP', 'idempotencyKey' => 'k1',
    ]);
} catch (ConflictException $e) {
    $caughtConflict = ($e->errorCode === 40901);
}
$runner->assertTrue($caughtConflict, 'payload mismatch throws ConflictException(40901)');

// 4. TTL 过期后允许重新创建
$now += OrderService::DEFAULT_IDEMPOTENCY_TTL + 60;
$o3 = $controller->create([
    'userId' => 'u1', 'itemId' => 'sku-1', 'quantity' => 2, 'unitPriceCents' => 500, 'idempotencyKey' => 'k1',
]);
$runner->assertTrue($o3->id !== $o1->id, 'expired idempotency key allows new order');

// 5. pageSize > 100 截断为 100（非重置为 20）且拒绝非法排序字段
$list = $controller->list(['userId' => 'u1', 'page' => 1, 'pageSize' => 500]);
$runner->assertTrue($list['page']['pageSize'] === 100, 'pageSize > 100 must clamp to 100');

$caughtSort = false;
try {
    $controller->list(['userId' => 'u1', 'sortBy' => 'evil_sql']);
} catch (InvalidInputException $e) {
    $caughtSort = ($e->errorCode === 40001);
}
$runner->assertTrue($caughtSort, 'unknown sortBy throws InvalidInputException(40001)');

// 6. 省略方向时升序，显式降序反转；不支持的方向不能被当作升序
$asc = $controller->list(['userId' => 'u1', 'pageSize' => 1]);
$desc = $controller->list(['userId' => 'u1', 'pageSize' => 1, 'sortOrder' => 'desc']);
$runner->assertTrue(
    $asc['items'][0]->id === $o1->id && $desc['items'][0]->id === $o3->id
        && $asc['page']['total'] === 2 && $desc['page']['total'] === 2,
    'sort direction changes the first filtered order without changing the total',
);

$caughtDirection = false;
try {
    $controller->list(['userId' => 'u1', 'sortOrder' => 'descending']);
} catch (InvalidInputException $e) {
    $caughtDirection = ($e->errorCode === 40001);
}
$runner->assertTrue($caughtDirection, 'unknown sortOrder throws InvalidInputException(40001)');

// 7. 嵌套事务拦截
$caughtNested = false;
try {
    $tx->run(static function () use ($tx): void {
        $tx->run(static function (): void {});
    });
} catch (NestedTransactionException) {
    $caughtNested = true;
}
$runner->assertTrue($caughtNested, 'nested transaction must be rejected');


// 8. 固定宽度整数总价：拒绝超范围的乘积，不修改已有订单。
foreach ([
    ['normal', 2, 25, 50],
    ['exact', 1, PHP_INT_MAX, PHP_INT_MAX],
    ['near', 2, intdiv(PHP_INT_MAX, 2), PHP_INT_MAX - 1],
    ['large-2', 2, intdiv(PHP_INT_MAX, 2) + 1, null],
    ['large-3', 3, intdiv(PHP_INT_MAX, 3) + 1, null],
] as [$key, $quantity, $price, $want]) {
    try {
        $order = $controller->create([
            'userId' => 'u-limit', 'itemId' => 'sku-1', 'quantity' => $quantity,
            'unitPriceCents' => $price, 'idempotencyKey' => $key,
        ]);
        $runner->assertTrue($want !== null && $order->totalCents === $want, $key . ' returns exact total');
    } catch (InvalidInputException $error) {
        $runner->assertTrue($want === null && $error->errorCode === 40001, $key . ' rejects out-of-range total');
    } catch (TypeError $error) {
        $runner->assertTrue(false, $key . ' must return domain validation, not TypeError');
    }
}
$stored = $controller->list(['userId' => 'u-limit']);
$runner->assertTrue($stored['page']['total'] === 3, 'only exact totals are stored');

// 9. 原始输入的整数字段不得靠强制转换通过。
$base = ['userId' => 'u-types', 'itemId' => 'sku', 'quantity' => 2, 'unitPriceCents' => 25];
foreach (['quantity', 'unitPriceCents', 'page', 'pageSize'] as $field) {
    foreach ([true, false, 1.25, '2', null, INF, NAN] as $case => $value) {
        $rejected = false;
        try {
            if ($field === 'quantity' || $field === 'unitPriceCents') {
                $controller->create(array_replace($base, [$field => $value, 'idempotencyKey' => "$field-$case"]));
            } else {
                $controller->list([$field => $value]);
            }
        } catch (InvalidInputException $error) {
            $rejected = $error->errorCode === 40001;
        }
        $runner->assertTrue($rejected, "$field case $case must reject non-integer input");
    }
}
$ok = $controller->create($base + ['idempotencyKey' => 'valid']);
$page = $controller->list(['userId' => 'u-types']);
$runner->assertTrue(
    $ok->totalCents === 50 && $page['page']['total'] === 1
        && $page['page']['page'] === 1 && $page['page']['pageSize'] === 20,
    'accept integer order, reject invalid writes, default omitted pagination',
);
$bounds = $controller->list(['page' => 0, 'pageSize' => 200]);
$runner->assertTrue(
    $bounds['page']['page'] === 1 && $bounds['page']['pageSize'] === 100,
    'valid integer paging still uses the service bounds',
);

// 10. 超过末页仍返回空列表；不得为该页计算可能溢出的偏移。
foreach ([
    ['u-types', 1, 2, 1, 1, 1],
    ['u-types', 2, 2, 1, 1, 0],
    ['u-types', PHP_INT_MAX, 2, 1, 1, 0],
    ['u-types', PHP_INT_MAX, 100, 1, 1, 0],
    ['u-empty', PHP_INT_MAX, 100, 0, 0, 0],
] as [$userId, $pageNo, $size, $total, $totalPages, $itemCount]) {
    try {
        $result = $controller->list(['userId' => $userId, 'page' => $pageNo, 'pageSize' => $size]);
        $runner->assertTrue(
            $result['page'] === ['page' => $pageNo, 'pageSize' => $size, 'total' => $total, 'totalPages' => $totalPages]
                && count($result['items']) === $itemCount,
            'paging preserves metadata and item count',
        );
    } catch (TypeError $error) {
        $runner->assertTrue(false, 'paging must not pass a floating-point offset to array_slice');
    }
}

// 11. 字符串字段不可自动吸收数字、布尔值和其他原始值。
$textRepo = new MemoryOrderRepository();
$textTx = new TransactionManager($textRepo);
$textController = new OrderController(new OrderService($textRepo, $textTx));
$sample = [
    'userId' => 'shop-01', 'itemId' => '0007', 'quantity' => 1,
    'unitPriceCents' => 25, 'idempotencyKey' => 'original',
];
foreach (['userId', 'itemId', 'idempotencyKey', 'couponCode', 'sortBy', 'sortOrder'] as $field) {
    foreach ([true, 42, 3.5, null] as $index => $value) {
        $rejected = false;
        try {
            if ($field === 'sortBy' || $field === 'sortOrder') {
                $textController->list([$field => $value]);
            } else {
                $textController->create(array_replace(
                    $sample,
                    ['idempotencyKey' => "$field-$index", $field => $value],
                ));
            }
        } catch (InvalidInputException $error) {
            $rejected = $error->errorCode === 40001 && ($error->context['field'] ?? null) === $field;
        }
        $runner->assertTrue($rejected, "$field case $index must reject non-string input before normalization");
    }
}
$saved = $textController->create($sample);
$withCoupon = $textController->create(array_replace(
    $sample,
    ['idempotencyKey' => 'explicit', 'couponCode' => '0009'],
));
$listed = $textController->list([]);
$runner->assertTrue(
    $saved->itemId === '0007' && $saved->couponCode === ''
        && $withCoupon->couponCode === '0009' && $listed['page']['total'] === 2
        && $textTx->rollbacks === 0,
    'omitted optional text uses defaults and numeric-looking string IDs remain unchanged',
);

// 12. 复合幂等键与载荷哈希不得发生分隔符碰撞。
$delimRepo = new MemoryOrderRepository();
$delimTx = new TransactionManager($delimRepo);
$delimController = new OrderController(new OrderService($delimRepo, $delimTx));
$d1 = $delimController->create([
    'userId' => 'a:b', 'itemId' => 'sku-1', 'quantity' => 1, 'unitPriceCents' => 100, 'idempotencyKey' => 'c',
]);
$d2 = $delimController->create([
    'userId' => 'a', 'itemId' => 'sku-1', 'quantity' => 1, 'unitPriceCents' => 100, 'idempotencyKey' => 'b:c',
]);
$runner->assertTrue($d1->id !== $d2->id, 'scopeKey must distinguish (a:b, c) from (a, b:c)');

$delimController->create([
    'userId' => 'u1', 'itemId' => 'a', 'quantity' => 1, 'unitPriceCents' => 100,
    'couponCode' => '1|q=1|p=100|c=x', 'idempotencyKey' => 'k-delim',
]);
$delimConflict = false;
try {
    $delimController->create([
        'userId' => 'u1', 'itemId' => 'a|q=1|p=100|c=1', 'quantity' => 1, 'unitPriceCents' => 100,
        'couponCode' => 'x', 'idempotencyKey' => 'k-delim',
    ]);
} catch (ConflictException $e) {
    $delimConflict = ($e->errorCode === 40901);
}
$runner->assertTrue($delimConflict, 'payloadHash must reject delimiter-crafted payload mismatch with 40901');

exit($runner->summary());
