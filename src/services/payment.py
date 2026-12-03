import asyncio
import logging
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Tuple
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.security import verify_prodamus_signature
from src.db.models import User, AssessmentSession, Payment, AccessEntitlement

logger = logging.getLogger(__name__)

_UUID_PREFIX_RE = re.compile(r"^[0-9a-fA-F-]{8,36}$")


def create_prodamus_payment_link(user_id: str, session_id: str, amount: float = 999.0) -> str:
    """
    Generate Prodamus checkout URL with session_id as order_id metadata.
    """
    order_id = f"SELFMANUAL-{session_id[:8]}-{int(datetime.now(timezone.utc).timestamp())}"
    
    params = {
        "do": "pay",
        "order_id": order_id,
        "sum": f"{amount:.2f}",
        "customer_extra": session_id,
        "products[0][name]": "SelfCode полная диагностика",
        "products[0][price]": f"{amount:.2f}",
        "products[0][quantity]": "1",
        "sys": "selfmanual_telegram_v1_3"
    }

    base_url = settings.PRODAMUS_PAYMENT_URL.rstrip("/")
    return f"{base_url}/?{urllib.parse.urlencode(params)}"


async def _send_payment_success_notification(target_chat: str, is_admin: bool):
    try:
        from aiogram import Bot
        from src.telegram.keyboards import get_main_reply_keyboard
        bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
        reply_kb = get_main_reply_keyboard(is_admin=is_admin, show_pay_button=False)
        pay_success_text = (
            "🎉 <b>Оплата успешно подтверждена!</b>\n\n"
            "Вам открыт полный доступ к <b>Этапу 2 (DEEP)</b>.\n"
            "Нажмите кнопку <b>«▶️ Продолжить диагностику»</b> ниже, чтобы перейти к исследованию ваших 46 шкал личности!"
        )
        await bot.send_message(chat_id=target_chat, text=pay_success_text, parse_mode="HTML", reply_markup=reply_kb)
        await bot.session.close()
    except Exception as notify_err:
        logger.error(f"Failed to send Telegram notification after Prodamus webhook: {notify_err}")


def _extract_order_prefix(*candidates: str) -> Optional[str]:
    """Extract 8-char session prefix from SELFMANUAL-<prefix>-<timestamp>."""
    for candidate in candidates:
        if candidate and candidate.startswith("SELFMANUAL-"):
            parts = candidate.split("-")
            if len(parts) >= 2 and parts[1].strip():
                return parts[1].strip()
    return None


async def process_prodamus_webhook(db: AsyncSession, payload: Dict[str, Any], background_tasks: BackgroundTasks = None) -> Tuple[bool, str]:
    """
    Idempotent Prodamus webhook callback handler.
    Validates HMAC signature, records payment, grants entitlement, unlocks DEEP phase,
    and sends an instant notification to the user in Telegram.
    """
    safe_log_payload = {k: v for k, v in payload.items() if k not in ("sign", "signature")}
    logger.info(f"Received Prodamus webhook callback payload: {safe_log_payload}")

    # 1. Verify signature
    if not verify_prodamus_signature(payload, settings.PRODAMUS_SECRET_KEY):
        logger.warning(f"Prodamus signature verification failed for payload keys: {list(payload.keys())}")
        return False, "Invalid signature"

    try:
        payment_status = str(payload.get("payment_status", "")).strip().lower()
        prodamus_order_id = str(payload.get("order_id") or "").strip()
        merchant_order_num = str(payload.get("order_num") or "").strip()
        order_id = prodamus_order_id or merchant_order_num
        session_id = str(payload.get("customer_extra") or payload.get("customer_number") or "").strip()

        # Always inspect merchant order_num first, because Prodamus puts its own numeric ID in order_id
        order_prefix = _extract_order_prefix(merchant_order_num, prodamus_order_id)

        # Only process successful payments
        if payment_status not in ("success", "paid", "1", "true"):
            logger.info(f"Ignored non-success payment status: {payment_status}")
            return True, f"Ignored non-success status: {payment_status}"

        # 2. Find assessment session with resilient fallback matching
        session = None
        if session_id:
            # 2a. Exact UUID match
            stmt = select(AssessmentSession).where(AssessmentSession.id == session_id)
            res = await db.execute(stmt)
            session = res.scalars().first()

            if not session and _UUID_PREFIX_RE.match(session_id):
                # 2b. Prefix match when customer_extra contains a valid UUID prefix
                stmt = (
                    select(AssessmentSession)
                    .where(AssessmentSession.id.startswith(session_id))
                    .order_by(AssessmentSession.created_at.desc())
                )
                res = await db.execute(stmt)
                session = res.scalars().first()

        if not session and order_prefix:
            # 2c. Fallback match by SELFMANUAL-<prefix>-<ts> from order_num (even if customer_extra was empty/edited)
            stmt = (
                select(AssessmentSession)
                .where(AssessmentSession.id.startswith(order_prefix))
                .order_by(AssessmentSession.created_at.desc())
            )
            res = await db.execute(stmt)
            session = res.scalars().first()

        if not session:
            logger.error(
                "Session '%s' (order_id='%s', order_num='%s', prefix='%s') not found for Prodamus payment",
                session_id,
                prodamus_order_id,
                merchant_order_num,
                order_prefix,
            )
            return False, f"Session '{session_id or merchant_order_num or prodamus_order_id}' not found"

        # 3. Check idempotent entitlement
        stmt_ent = select(AccessEntitlement).where(
            AccessEntitlement.session_id == session.id,
            AccessEntitlement.entitlement_type == "FULL_REPORT"
        )
        res_ent = await db.execute(stmt_ent)
        existing_ent = res_ent.scalars().first()

        if existing_ent:
            if session.phase == "CORE_READY":
                session.phase = "DEEP_UNLOCKED"
                if not session.paid_at:
                    session.paid_at = datetime.now(timezone.utc)
                await db.commit()
            logger.info(f"Entitlement already granted for session {session.id}")
            return True, "Entitlement already granted"

        # 4. Safe amount parsing
        raw_sum = payload.get("sum")
        try:
            if isinstance(raw_sum, (int, float)):
                amount_val = float(raw_sum)
            elif isinstance(raw_sum, str):
                amount_val = float(raw_sum.replace(",", ".").strip())
            else:
                amount_val = 999.0
        except (ValueError, TypeError):
            amount_val = 999.0

        # 5. Safe string coercion & length limits for DB columns
        stored_order_id = order_id[:100] if order_id else None
        raw_provider_payment_id = payload.get("payment_id")
        provider_payment_id = (
            str(raw_provider_payment_id).strip()[:100]
            if raw_provider_payment_id not in (None, "")
            else None
        )
        raw_payment_method = payload.get("payment_type")
        payment_method = (
            str(raw_payment_method).strip()[:255]
            if raw_payment_method not in (None, "")
            else None
        )

        # 6. Create or update payment record
        payment = None
        if stored_order_id:
            stmt_pay = select(Payment).where(Payment.prodamus_order_id == stored_order_id)
            res_pay = await db.execute(stmt_pay)
            payment = res_pay.scalars().first()

        if not payment:
            payment = Payment(
                user_id=session.user_id,
                session_id=session.id,
                amount=amount_val,
                status="PAID",
                prodamus_order_id=stored_order_id,
                provider_payment_id=provider_payment_id,
                payment_method=payment_method
            )
            db.add(payment)
        else:
            payment.status = "PAID"
            if payment_method and not payment.payment_method:
                payment.payment_method = payment_method

        # 7. Grant access entitlement
        entitlement = AccessEntitlement(
            user_id=session.user_id,
            session_id=session.id,
            entitlement_type="FULL_REPORT",
            source="payment",
            status="ACTIVE"
        )
        db.add(entitlement)

        # 8. Transition session phase to DEEP_UNLOCKED
        session.phase = "DEEP_UNLOCKED"
        session.paid_at = datetime.now(timezone.utc)

        await db.commit()
        logger.info(f"Prodamus payment successfully verified for user {session.user_id}, session {session.id}")

        # 9. Push real-time Telegram notification to user asynchronously
        try:
            if settings.TELEGRAM_BOT_TOKEN:
                stmt_u = select(User).where(User.id == session.user_id)
                res_u = await db.execute(stmt_u)
                user = res_u.scalars().first()
                if user:
                    target_chat = user.chat_id or user.telegram_user_id
                    if target_chat:
                        asyncio.create_task(_send_payment_success_notification(target_chat, user.is_admin))
        except Exception as notify_err:
            logger.error(f"Failed to queue Telegram notification after Prodamus webhook: {notify_err}")

        return True, "Payment verified and DEEP unlocked"

    except Exception as e:
        logger.exception(f"Unexpected error in process_prodamus_webhook: {e}")
        return False, f"Internal processing error: {str(e)}"

