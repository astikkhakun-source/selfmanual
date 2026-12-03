import pytest
import urllib.parse
from sqlalchemy import select
from src.core.config import settings
from src.core.security import (
    compute_prodamus_signature,
    parse_prodamus_form_body,
    verify_prodamus_signature,
)
from src.services.payment import process_prodamus_webhook
from src.db.models import User, AssessmentSession, Payment, AccessEntitlement

SECRET_KEY = "test_webhook_secret_key_123"


@pytest.mark.asyncio
async def test_prodamus_webhook_fallback_prefix_matching(db_session):
    user = User(telegram_user_id=999888777, chat_id=999888777, username="test_pay_user")
    db_session.add(user)
    await db_session.flush()

    full_session_id = "0ae3f044-1791-4385-b218-000000000000"
    session = AssessmentSession(
        id=full_session_id,
        user_id=user.id,
        phase="CORE_IN_PROGRESS",
        status="ACTIVE"
    )
    db_session.add(session)
    await db_session.commit()

    payload = {
        "order_id": "49601648",
        "order_num": "SELFMANUAL-0ae3f044-1791385218",
        "sum": "999,00",
        "customer_extra": "0ae3f044",
        "payment_status": "success",
        "payment_type": "СБП"
    }
    payload["sign"] = compute_prodamus_signature(payload, SECRET_KEY, escape_slashes=False)

    original_key = settings.PRODAMUS_SECRET_KEY
    settings.PRODAMUS_SECRET_KEY = SECRET_KEY
    try:
        success, msg = await process_prodamus_webhook(db_session, payload)
        assert success is True
        assert msg == "Payment verified and DEEP unlocked"

        updated_session = (await db_session.execute(
            select(AssessmentSession).where(AssessmentSession.id == full_session_id)
        )).scalars().first()
        assert updated_session.phase == "DEEP_UNLOCKED"
        assert updated_session.paid_at is not None

        entitlement = (await db_session.execute(
            select(AccessEntitlement).where(AccessEntitlement.session_id == full_session_id)
        )).scalars().first()
        assert entitlement is not None
        assert entitlement.entitlement_type == "FULL_REPORT"

        payment = (await db_session.execute(
            select(Payment).where(Payment.session_id == full_session_id)
        )).scalars().first()
        assert payment is not None
        assert payment.amount == 999.0
    finally:
        settings.PRODAMUS_SECRET_KEY = original_key


@pytest.mark.asyncio
async def test_prodamus_webhook_php_escaped_slash_and_long_payment_type(db_session):
    """Verify PHP json_encode slash-escaped HMAC and payment_type > 50 chars."""
    user = User(telegram_user_id=999888778, chat_id=999888778, username="card_user")
    db_session.add(user)
    await db_session.flush()

    full_session_id = "b792b410-3ca2-4ab4-a7a9-71cf6b8d3fae"
    session = AssessmentSession(
        id=full_session_id,
        user_id=user.id,
        phase="CORE_READY",
        status="ACTIVE"
    )
    db_session.add(session)
    await db_session.commit()

    long_payment_type = "Оплата картой, выпущенной в РФ (Visa/MasterCard/МИР) — SberPay"
    assert len(long_payment_type) > 50

    payload = {
        "order_id": "51234567",
        "order_num": "SELFMANUAL-b792b410-1796000000",
        "sum": "999.00",
        "customer_extra": full_session_id,
        "payment_status": "success",
        "payment_type": long_payment_type,
        "payment_id": 123456789,
        "products": [{"name": "SelfCode полная диагностика", "price": "999.00", "quantity": "1", "sum": "999.00"}],
    }
    # Prodamus PHP Hmac::create escapes '/' as '\/'
    payload["sign"] = compute_prodamus_signature(payload, SECRET_KEY, escape_slashes=True)

    original_key = settings.PRODAMUS_SECRET_KEY
    settings.PRODAMUS_SECRET_KEY = SECRET_KEY
    try:
        success, msg = await process_prodamus_webhook(db_session, payload)
        assert success is True
        assert msg == "Payment verified and DEEP unlocked"

        payment = (await db_session.execute(
            select(Payment).where(Payment.session_id == full_session_id)
        )).scalars().first()
        assert payment is not None
        assert payment.payment_method == long_payment_type
        assert payment.provider_payment_id == "123456789"
    finally:
        settings.PRODAMUS_SECRET_KEY = original_key


@pytest.mark.asyncio
async def test_prodamus_webhook_order_num_fallback_when_customer_extra_edited(db_session):
    """Verify session lookup via order_num even if customer_extra is empty or overwritten by user."""
    user = User(telegram_user_id=999888779, chat_id=999888779, username="edited_extra_user")
    db_session.add(user)
    await db_session.flush()

    full_session_id = "c9a1d2e3-1111-2222-3333-444455556666"
    session = AssessmentSession(
        id=full_session_id,
        user_id=user.id,
        phase="CORE_READY",
        status="ACTIVE"
    )
    db_session.add(session)
    await db_session.commit()

    payload = {
        "order_id": "51999999",
        "order_num": "SELFMANUAL-c9a1d2e3-1796000123",
        "sum": "999.00",
        "customer_extra": "Полина",  # User overwrote comment field on payment form
        "payment_status": "success",
        "payment_type": "СБП",
    }
    payload["sign"] = compute_prodamus_signature(payload, SECRET_KEY, escape_slashes=True)

    original_key = settings.PRODAMUS_SECRET_KEY
    settings.PRODAMUS_SECRET_KEY = SECRET_KEY
    try:
        success, msg = await process_prodamus_webhook(db_session, payload)
        assert success is True
        assert msg == "Payment verified and DEEP unlocked"

        updated_session = (await db_session.execute(
            select(AssessmentSession).where(AssessmentSession.id == full_session_id)
        )).scalars().first()
        assert updated_session.phase == "DEEP_UNLOCKED"
    finally:
        settings.PRODAMUS_SECRET_KEY = original_key


def test_parse_prodamus_form_body_and_verify():
    """Verify nested PHP form-urlencoded parsing with empty fields and slash signature."""
    raw = urllib.parse.urlencode([
        ("order_id", "52000001"),
        ("order_num", "SELFMANUAL-12345678-1796000999"),
        ("sum", "999.00"),
        ("vk_user_id", ""),
        ("payment_type", "Visa/MasterCard"),
        ("products[0][name]", "SelfCode полная диагностика"),
        ("products[0][price]", "999.00"),
        ("products[0][quantity]", "1"),
        ("products[0][sum]", "999.00"),
    ])
    parsed = parse_prodamus_form_body(raw)
    assert parsed["vk_user_id"] == ""
    assert isinstance(parsed["products"], list)
    assert parsed["products"][0]["name"] == "SelfCode полная диагностика"

    parsed["sign"] = "Sign: " + compute_prodamus_signature(parsed, SECRET_KEY, escape_slashes=True)
    assert verify_prodamus_signature(parsed, SECRET_KEY) is True
