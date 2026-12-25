"""Accounting helpers for independent club customers."""


def customer_has_history(customer):
    return any(getattr(customer, name).exists() for name in (
        "payments", "transactions", "visits", "enrollments", "single_sessions",
    ))


def payment_transactions(payment):
    # The first receipt is a legacy FK; every subsequent receipt is a
    # protected installment. Never derive cash from price or today's tariff.
    initial = [payment.related_transaction] if payment.related_transaction_id else []
    return initial + [row.transaction for row in payment.installments.all()]


def payment_refund_amount(payment):
    return sum(refund.amount for tx in payment_transactions(payment)
               for refund in tx.refunds.all() if refund.status == "completed")


def payment_queryset(qs):
    return qs.select_related("customer", "related_transaction", "related_course").prefetch_related(
        "related_transaction__refunds", "installments__transaction__refunds",
    )
