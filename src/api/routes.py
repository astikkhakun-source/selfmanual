import json
import logging
from typing import Dict, Any
from fastapi import APIRouter, Depends, Request, HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import parse_prodamus_form_body
from src.db.base import get_db, AsyncSessionLocal
from src.db.models import WebhookLog
from src.services.payment import process_prodamus_webhook

logger = logging.getLogger(__name__)
router = APIRouter()


async def _record_webhook_audit(
    payload: Dict[str, Any],
    http_status: int,
    result_message: str,
    raw_preview: str = "",
) -> None:
    """Best-effort audit log for incoming Prodamus webhooks (isolated transaction)."""
    try:
        safe_payload = {k: v for k, v in payload.items() if k not in ("sign", "signature")} if isinstance(payload, dict) else {}
        if not safe_payload and raw_preview:
            safe_payload = {"_raw_preview": raw_preview[:2000]}

        async with AsyncSessionLocal() as log_db:
            entry = WebhookLog(
                provider="prodamus",
                order_id=str(payload.get("order_id") or "")[:100] or None,
                order_num=str(payload.get("order_num") or "")[:100] or None,
                payment_status=str(payload.get("payment_status") or "")[:50] or None,
                payment_type=str(payload.get("payment_type") or "")[:255] or None,
                session_id=str(payload.get("customer_extra") or payload.get("customer_number") or "")[:100] or None,
                http_status=http_status,
                result_message=str(result_message)[:500],
                payload_json=safe_payload,
            )
            log_db.add(entry)
            await log_db.commit()
    except Exception as log_err:
        logger.warning(f"Failed to write webhook_logs audit record: {log_err}")


@router.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok", "service": "selfmanual-backend", "version": "1.3"}


@router.post("/payment/prodamus/webhook")
async def prodamus_webhook(request: Request, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """
    Handle Prodamus payment callback webhook.
    Accepts JSON or PHP-style application/x-www-form-urlencoded payloads.
    """
    payload: Dict[str, Any] = {}
    raw_text = ""

    try:
        raw_body = await request.body()
        raw_text = raw_body.decode("utf-8", errors="replace")

        parsed = None
        try:
            candidate = json.loads(raw_text)
            if isinstance(candidate, dict):
                parsed = candidate
        except (json.JSONDecodeError, ValueError):
            parsed = None

        if parsed is not None:
            payload = parsed
        else:
            payload = parse_prodamus_form_body(raw_text)

        # Check HTTP headers for 'Sign' if missing in payload
        if "sign" not in payload and "signature" not in payload:
            header_sign = (
                request.headers.get("Sign")
                or request.headers.get("sign")
                or request.headers.get("X-Sign")
                or request.headers.get("Signature")
                or request.headers.get("signature")
            )
            if header_sign:
                header_sign = header_sign.strip()
                if header_sign.lower().startswith("sign:"):
                    header_sign = header_sign[5:].strip()
                payload["sign"] = header_sign

        logger.info(
            "Incoming Prodamus webhook: content_type=%s keys=%s order_id=%s order_num=%s payment_status=%s payment_type=%s",
            request.headers.get("content-type"),
            list(payload.keys()),
            payload.get("order_id"),
            payload.get("order_num"),
            payload.get("payment_status"),
            payload.get("payment_type"),
        )

        success, msg = await process_prodamus_webhook(db, payload, background_tasks)

        if not success:
            logger.warning(f"Prodamus webhook failed verification/processing: {msg}")
            await _record_webhook_audit(payload, status.HTTP_400_BAD_REQUEST, msg, raw_text)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=msg
            )

        logger.info(f"Prodamus webhook processed successfully: {msg}")
        await _record_webhook_audit(payload, status.HTTP_200_OK, msg, raw_text)
        return {"status": "success", "message": msg}

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error processing Prodamus webhook")
        await _record_webhook_audit(payload, status.HTTP_500_INTERNAL_SERVER_ERROR, str(e), raw_text)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )
