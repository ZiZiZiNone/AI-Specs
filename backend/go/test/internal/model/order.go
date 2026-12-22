package model

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"strconv"
	"strings"
	"time"
)

var (
	ErrInvalidInput      = errors.New("invalid input")
	ErrConflict          = errors.New("idempotency conflict")
	ErrNotFound          = errors.New("order not found")
	ErrUnknownSortField  = errors.New("unknown sort field")
	ErrNestedTransaction = errors.New("nested transaction not supported")
)

const (
	DefaultPageSize = 20
	MaxPageSize     = 100
)

type Order struct {
	Seq            int64
	ID             string
	UserID         string
	ItemID         string
	Quantity       int
	UnitPriceCents int64
	TotalCents     int64
	CouponCode     string
	Status         string
	IdempotencyKey string
	PayloadHash    string
	IdemExpiresAt  time.Time
	CreatedAt      time.Time
}

type OrderFilter struct {
	UserID    string
	Status    string
	Page      int
	PageSize  int
	SortBy    string
	SortOrder string
}

type PageResult struct {
	Items      []Order
	Total      int
	Page       int
	PageSize   int
	TotalPages int
}

type PayloadInput struct {
	UserID         string
	ItemID         string
	Quantity       int
	UnitPriceCents int64
	CouponCode     string
}

func writeLenPrefixedField(b *strings.Builder, value string) {
	b.WriteString(strconv.Itoa(len(value)))
	b.WriteByte(':')
	b.WriteString(value)
	b.WriteByte(';')
}

// ComputePayloadHash 使用长度前缀编码对全部关键业务载荷生成无歧义确定性哈希。
func ComputePayloadHash(in PayloadInput) string {
	var b strings.Builder
	writeLenPrefixedField(&b, in.UserID)
	writeLenPrefixedField(&b, in.ItemID)
	writeLenPrefixedField(&b, strconv.Itoa(in.Quantity))
	writeLenPrefixedField(&b, strconv.FormatInt(in.UnitPriceCents, 10))
	writeLenPrefixedField(&b, in.CouponCode)
	sum := sha256.Sum256([]byte(b.String()))
	return hex.EncodeToString(sum[:])
}
