<?php
declare(strict_types=1);

namespace App;

final class OrderController
{
    public function __construct(private readonly OrderService $service) {}

    /**
     * @param array{userId: string, itemId: string, quantity: int, unitPriceCents: int, idempotencyKey: string, couponCode?: string} $payload
     */
    public function create(array $payload): OrderResult
    {
        return $this->service->create(new OrderInput(
            userId: self::readString($payload, 'userId'),
            itemId: self::readString($payload, 'itemId'),
            quantity: self::readInteger($payload, 'quantity'),
            unitPriceCents: self::readInteger($payload, 'unitPriceCents'),
            idempotencyKey: self::readString($payload, 'idempotencyKey'),
            couponCode: self::readString($payload, 'couponCode', ''),
        ));
    }

    /**
     * @param array{userId?: string, page?: int, pageSize?: int, sortBy?: string, sortOrder?: string} $query
     * @return array{items: list<OrderResult>, page: array{page: int, pageSize: int, total: int, totalPages: int}}
     */
    public function list(array $query): array
    {
        return $this->service->list(new ListOrdersQuery(
            userId: self::readString($query, 'userId', ''),
            page: self::readInteger($query, 'page', 1),
            pageSize: self::readInteger($query, 'pageSize', OrderService::DEFAULT_PAGE_SIZE),
            sortBy: self::readString($query, 'sortBy', 'created_at'),
            sortOrder: self::readString($query, 'sortOrder', 'asc'),
        ));
    }

    /** @param array<string, mixed> $input */
    private static function readString(array $input, string $field, ?string $default = null): string
    {
        $value = array_key_exists($field, $input) ? $input[$field] : $default;
        if (!is_string($value)) {
            throw new InvalidInputException('Expected string input', ['field' => $field]);
        }
        return $value;
    }

    /** @param array<string, mixed> $input */
    private static function readInteger(array $input, string $field, ?int $default = null): int
    {
        $value = array_key_exists($field, $input) ? $input[$field] : $default;
        if (!is_int($value)) {
            throw new InvalidInputException('Expected integer input', ['field' => $field]);
        }
        return $value;
    }
}
