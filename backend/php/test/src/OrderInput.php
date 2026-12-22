<?php
declare(strict_types=1);

namespace App;

final readonly class OrderInput
{
    public function __construct(
        public string $userId,
        public string $itemId,
        public int $quantity,
        public int $unitPriceCents,
        public string $idempotencyKey,
        public string $couponCode = '',
    ) {}

    public function payloadHash(): string
    {
        $parts = [
            $this->userId,
            $this->itemId,
            (string) $this->quantity,
            (string) $this->unitPriceCents,
            $this->couponCode,
        ];
        $encoded = '';
        foreach ($parts as $part) {
            $encoded .= strlen($part) . ':' . $part . ';';
        }
        return hash('sha256', $encoded);
    }
}
