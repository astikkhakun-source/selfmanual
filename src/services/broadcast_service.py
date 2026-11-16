import asyncio
import logging
from datetime import datetime
from typing import Optional, List, Tuple
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession
from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest, TelegramRetryAfter

from src.db.base import AsyncSessionLocal
from src.db.models import BroadcastCampaign, User
from src.telegram.keyboards import get_broadcast_test_action_keyboard

logger = logging.getLogger("broadcast_service")


async def get_or_create_draft(
    db: AsyncSession,
    user_id: Optional[str] = None,
    broadcast_id: Optional[str] = None
) -> BroadcastCampaign:
    """Find draft or existing broadcast by ID, or create a new empty one."""
    if broadcast_id:
        stmt = select(BroadcastCampaign).where(BroadcastCampaign.id == broadcast_id)
        res = await db.execute(stmt)
        broadcast = res.scalars().first()
        if broadcast:
            return broadcast

    broadcast = BroadcastCampaign(
        created_by_user_id=user_id,
        text="",
        status="DRAFT"
    )
    db.add(broadcast)
    await db.commit()
    await db.refresh(broadcast)
    return broadcast


async def get_broadcast_by_id(db: AsyncSession, broadcast_id: str) -> Optional[BroadcastCampaign]:
    """Retrieve broadcast campaign by UUID."""
    stmt = select(BroadcastCampaign).where(BroadcastCampaign.id == broadcast_id)
    res = await db.execute(stmt)
    return res.scalars().first()


async def get_all_broadcasts(
    db: AsyncSession,
    page: int = 1,
    page_size: int = 6
) -> Tuple[List[BroadcastCampaign], int]:
    """Retrieve paginated broadcasts for archive view."""
    stmt_count = select(func.count(BroadcastCampaign.id))
    res_count = await db.execute(stmt_count)
    total = res_count.scalar() or 0

    offset = (page - 1) * page_size
    stmt = (
        select(BroadcastCampaign)
        .order_by(desc(BroadcastCampaign.created_at))
        .offset(offset)
        .limit(page_size)
    )
    res = await db.execute(stmt)
    items = res.scalars().all()
    return items, total


async def delete_broadcast_by_id(db: AsyncSession, broadcast_id: str) -> bool:
    """Delete a broadcast from database."""
    stmt = select(BroadcastCampaign).where(BroadcastCampaign.id == broadcast_id)
    res = await db.execute(stmt)
    broadcast = res.scalars().first()
    if broadcast:
        await db.delete(broadcast)
        await db.commit()
        return True
    return False


async def send_single_packet(
    bot: Bot,
    chat_id: int,
    text: str,
    media_type: Optional[str] = None,
    media_file_id: Optional[str] = None,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    force_split: bool = False
) -> Tuple[str, Optional[str]]:
    """
    Sends message packet with media and keyboard to a specific chat.
    If media caption <= 1024 chars, sends in 1 single message.
    Otherwise sends media first, then text message with keyboard.
    Returns (status, media_file_id).
    """
    try:
        if media_type and media_file_id:
            caption_too_long = len(text) > 1024 or force_split

            if not caption_too_long:
                # Send as single media message with caption + keyboard
                if media_type == "photo":
                    msg = await bot.send_photo(
                        chat_id=chat_id,
                        photo=media_file_id,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=ParseMode.HTML
                    )
                    return "success", msg.photo[-1].file_id if msg.photo else media_file_id
                elif media_type == "video":
                    msg = await bot.send_video(
                        chat_id=chat_id,
                        video=media_file_id,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=ParseMode.HTML
                    )
                    return "success", msg.video.file_id if msg.video else media_file_id
                elif media_type == "animation":
                    msg = await bot.send_animation(
                        chat_id=chat_id,
                        animation=media_file_id,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=ParseMode.HTML
                    )
                    return "success", msg.animation.file_id if msg.animation else media_file_id
                elif media_type == "document":
                    msg = await bot.send_document(
                        chat_id=chat_id,
                        document=media_file_id,
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode=ParseMode.HTML
                    )
                    return "success", msg.document.file_id if msg.document else media_file_id

            # Caption too long: send media first, then text + buttons
            if media_type == "photo":
                await bot.send_photo(chat_id=chat_id, photo=media_file_id)
            elif media_type == "video":
                await bot.send_video(chat_id=chat_id, video=media_file_id)
            elif media_type == "animation":
                await bot.send_animation(chat_id=chat_id, animation=media_file_id)
            elif media_type == "document":
                await bot.send_document(chat_id=chat_id, document=media_file_id)

            await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True
            )
            return "success", media_file_id
        else:
            # Text only
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True
            )
            return "success", None

    except TelegramRetryAfter as e:
        logger.warning(f"Flood limit exceeded. Sleeping {e.retry_after}s for chat {chat_id}...")
        await asyncio.sleep(e.retry_after + 1)
        return await send_single_packet(
            bot, chat_id, text, media_type, media_file_id, reply_markup, force_split
        )
    except TelegramForbiddenError:
        logger.info(f"Bot blocked or chat deleted by user {chat_id}.")
        return "blocked", None
    except TelegramBadRequest as e:
        if "caption is too long" in str(e).lower() and not force_split:
            logger.info(f"Retrying with split for {chat_id}...")
            return await send_single_packet(
                bot, chat_id, text, media_type, media_file_id, reply_markup, force_split=True
            )
        logger.warning(f"Bad request for user {chat_id}: {e}")
        return "bad_request", None
    except Exception as e:
        logger.error(f"Error sending broadcast packet to {chat_id}: {e}")
        return "error", None


async def send_test_to_admins(
    bot: Bot,
    db: AsyncSession,
    broadcast: BroadcastCampaign,
    initiator_chat_id: Optional[int] = None
) -> Tuple[int, int]:
    """
    Sends the broadcast packet ONLY to administrators with action buttons underneath.
    Returns (total_admins, successful_sends).
    """
    stmt = select(User).where(User.is_admin == True)
    res = await db.execute(stmt)
    admins = res.scalars().all()

    target_chats = set()
    for a in admins:
        cid = a.chat_id or a.telegram_user_id
        if cid:
            target_chats.add(cid)

    if initiator_chat_id:
        target_chats.add(initiator_chat_id)

    # Prepare action keyboard containing target button + Admin Controls
    markup = get_broadcast_test_action_keyboard(
        broadcast_id=broadcast.id,
        button_text=broadcast.button_text,
        button_url=broadcast.button_url
    )

    test_text = f"🧪 <b>[ТЕСТОВЫЙ ПРЕДПРОСМОТР РАССЫЛКИ]</b>\n\n{broadcast.text}"

    success_count = 0
    for chat_id in target_chats:
        status, _ = await send_single_packet(
            bot=bot,
            chat_id=chat_id,
            text=test_text,
            media_type=broadcast.media_type,
            media_file_id=broadcast.media_file_id,
            reply_markup=markup
        )
        if status == "success":
            success_count += 1
        await asyncio.sleep(0.05)

    return len(target_chats), success_count


async def run_live_broadcast(
    bot: Bot,
    broadcast_id: str,
    initiator_chat_id: Optional[int] = None
):
    """
    Background execution of live broadcast across all active users.
    Tracks statistics, safe rate limit, and notifies admin upon completion.
    """
    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if not broadcast:
            logger.error(f"Broadcast {broadcast_id} not found for live run.")
            return

        # Mark in progress
        broadcast.status = "IN_PROGRESS"
        await db.commit()

        # Query all active users
        query = select(User.chat_id, User.telegram_user_id).where(User.deleted_at.is_(None))
        result = await db.execute(query)
        seen = set()
        unique_chat_ids = []
        for row in result.all():
            cid = row.chat_id or row.telegram_user_id
            if cid and cid not in seen:
                seen.add(cid)
                unique_chat_ids.append(cid)

        total = len(unique_chat_ids)
        stats = {"success": 0, "blocked": 0, "bad_request": 0, "error": 0}

        # Target user keyboard (only the target button, no admin controls)
        user_markup = None
        if broadcast.button_text and broadcast.button_url:
            user_markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text=broadcast.button_text, url=broadcast.button_url)]
                ]
            )

        cached_file_id = broadcast.media_file_id

        logger.info(f"🚀 Starting live broadcast {broadcast.id} for {total} users.")

        for idx, chat_id in enumerate(unique_chat_ids, 1):
            status, new_file_id = await send_single_packet(
                bot=bot,
                chat_id=chat_id,
                text=broadcast.text,
                media_type=broadcast.media_type,
                media_file_id=cached_file_id,
                reply_markup=user_markup
            )
            if new_file_id and not cached_file_id:
                cached_file_id = new_file_id

            stats[status] = stats.get(status, 0) + 1

            # Update progress in logs every 25 users
            if idx % 25 == 0 or idx == total:
                logger.info(
                    f"Broadcast {broadcast.id} progress: {idx}/{total} "
                    f"(Success: {stats['success']}, Blocked: {stats['blocked']})"
                )

            # Telegram rate limit compliance (~12 msg/sec)
            await asyncio.sleep(0.08)

        # Update broadcast status & metrics in DB
        broadcast.status = "SENT"
        broadcast.sent_at = datetime.utcnow()
        broadcast.recipients_count = total
        broadcast.success_count = stats["success"]
        broadcast.blocked_count = stats["blocked"]
        broadcast.failed_count = stats["bad_request"] + stats["error"]
        await db.commit()

        # Notify initiator & admins
        summary_msg = (
            "🏁 <b>РАССЫЛКА УСПЕШНО ЗАВЕРШЕНА!</b>\n\n"
            f"📋 <b>Кампания:</b> <code>{broadcast.id[:8]}...</code>\n"
            f"👥 Всего получателей: <b>{total}</b>\n"
            f"✅ Успешно доставлено: <b>{stats['success']}</b>\n"
            f"🚫 Заблокировали бота: <b>{stats['blocked']}</b>\n"
            f"⚠️ Ошибок отправки: <b>{stats['bad_request'] + stats['error']}</b>"
        )

        if initiator_chat_id:
            try:
                await bot.send_message(chat_id=initiator_chat_id, text=summary_msg, parse_mode="HTML")
            except Exception as e:
                logger.error(f"Failed to notify initiator {initiator_chat_id}: {e}")
