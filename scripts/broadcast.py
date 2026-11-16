import sys
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import asyncio
import argparse
import logging
from typing import Optional
from sqlalchemy import select
from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest, TelegramRetryAfter

from src.core.config import settings
from src.db.base import AsyncSessionLocal
from src.db.models import User

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("broadcast")


DEFAULT_MESSAGE = """<b>Привет!</b>

Это тестовое сообщение рассылки."""


async def get_target_users():
    """Retrieve all active users with chat_id from the database."""
    async with AsyncSessionLocal() as session:
        query = select(User.chat_id, User.telegram_user_id, User.username).where(User.deleted_at.is_(None))
        result = await session.execute(query)
        # Deduplicate chat_ids
        seen = set()
        unique_users = []
        for row in result.all():
            cid = row.chat_id or row.telegram_user_id
            if cid and cid not in seen:
                seen.add(cid)
                unique_users.append(row)
        return unique_users


async def send_broadcast_packet(
    bot: Bot,
    chat_id: int,
    text: str,
    photo_input: Optional[any] = None,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    force_split: bool = False
) -> tuple[str, Optional[str]]:
    """
    Sends message packet to chat_id.
    - If photo is provided and len(text) <= 1024 (and not force_split):
      Sends as 1 single message (photo with caption and inline button).
    - If text > 1024 or force_split:
      Sends photo first, then text message with inline button.
    - If no photo:
      Sends text message with inline button.
    Returns (status, photo_file_id).
    """
    photo_file_id = None
    try:
        if photo_input:
            if len(text) <= 1024 and not force_split:
                # Option 1: Single message (Photo + Caption + Button)
                msg = await bot.send_photo(
                    chat_id=chat_id,
                    photo=photo_input,
                    caption=text,
                    reply_markup=reply_markup
                )
                if msg.photo:
                    photo_file_id = msg.photo[-1].file_id
            else:
                # Option 2: Split messages (Photo, then Text + Button)
                msg_photo = await bot.send_photo(chat_id=chat_id, photo=photo_input)
                if msg_photo.photo:
                    photo_file_id = msg_photo.photo[-1].file_id

                await bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    reply_markup=reply_markup,
                    disable_web_page_preview=True
                )
        else:
            # Option 3: Text only + Button
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=True
            )
        return "success", photo_file_id
    except TelegramRetryAfter as e:
        logger.warning(f"Flood limit exceeded. Sleeping {e.retry_after} seconds for chat {chat_id}...")
        await asyncio.sleep(e.retry_after + 1)
        return await send_broadcast_packet(bot, chat_id, text, photo_input, reply_markup, force_split)
    except TelegramForbiddenError:
        logger.info(f"Bot blocked or chat deleted by user {chat_id}.")
        return "blocked", None
    except TelegramBadRequest as e:
        # If Telegram rejected caption length, try fallback to 2 separate messages
        if "caption is too long" in str(e).lower() and photo_input and not force_split:
            logger.info(f"Caption too long for {chat_id}, retrying as split messages...")
            return await send_broadcast_packet(bot, chat_id, text, photo_input, reply_markup, force_split=True)
        logger.warning(f"Bad request for user {chat_id}: {e}")
        return "bad_request", None
    except Exception as e:
        logger.error(f"Unexpected error sending to {chat_id}: {e}")
        return "error", None


async def run_broadcast(
    text: str,
    photo_path: Optional[str] = None,
    button_text: Optional[str] = None,
    button_url: Optional[str] = None,
    test_user_id: Optional[int] = None,
    force_split: bool = False,
    auto_confirm: bool = False
):
    if not settings.TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN не задан в .env!")
        return

    bot = Bot(
        token=settings.TELEGRAM_BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )

    markup = None
    if button_text and button_url:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=button_text, url=button_url)]
            ]
        )

    try:
        # Determine photo input
        current_photo_input = None
        cached_file_id = None
        if photo_path:
            if Path(photo_path).exists():
                current_photo_input = FSInputFile(photo_path)
            elif len(photo_path) > 20 and not Path(photo_path).is_file():
                # Treat as Telegram file_id directly
                cached_file_id = photo_path
                current_photo_input = photo_path
            else:
                logger.warning(f"Файл фото '{photo_path}' не найден! Рассылка будет отправлена без фото.")

        if test_user_id:
            logger.info(f"--- ТЕСТОВЫЙ ЗАПУСК ДЛЯ USER_ID={test_user_id} ---")
            status, file_id = await send_broadcast_packet(
                bot=bot,
                chat_id=test_user_id,
                text=text,
                photo_input=current_photo_input,
                reply_markup=markup,
                force_split=force_split
            )
            if status == "success":
                logger.info(f"✅ Тестовое сообщение успешно отправлено! (Photo file_id: {file_id})")
            else:
                logger.error(f"❌ Ошибка отправки тестового сообщения: {status}")
            return

        users = await get_target_users()
        total = len(users)
        logger.info(f"--- ПОДГОТОВКА К БОЕВОЙ РАССЫЛКЕ ДЛЯ {total} ПОЛЬЗОВАТЕЛЕЙ ---")

        if not auto_confirm:
            print(f"\n⚠️  ВНИМАНИЕ! Будет запущена рассылка для {total} пользователей.")
            confirm = input("Вы уверены, что хотите продолжить? Введите 'yes' или 'да' для подтверждения: ")
            if confirm.strip().lower() not in ["yes", "y", "да", "д"]:
                logger.info("Рассылка отменена пользователем.")
                return

        stats = {"success": 0, "blocked": 0, "bad_request": 0, "error": 0}

        for idx, user in enumerate(users, 1):
            chat_id = user.chat_id or user.telegram_user_id
            
            # Use cached file_id if available to avoid uploading the file every time
            photo_to_send = cached_file_id if cached_file_id else current_photo_input

            status, new_file_id = await send_broadcast_packet(
                bot=bot,
                chat_id=chat_id,
                text=text,
                photo_input=photo_to_send,
                reply_markup=markup,
                force_split=force_split
            )
            if new_file_id and not cached_file_id:
                cached_file_id = new_file_id

            stats[status] = stats.get(status, 0) + 1

            if idx % 10 == 0 or idx == total:
                logger.info(f"Прогресс: {idx}/{total} (Успешно: {stats['success']}, Заблокировали: {stats['blocked']})")

            # Rate limit protection (Telegram limit ~30 messages/sec)
            await asyncio.sleep(0.08)

        logger.info(
            f"\n=== ИТОГИ РАССЫЛКИ ===\n"
            f"Всего пользователей: {total}\n"
            f"Успешно доставлено: {stats['success']}\n"
            f"Бот заблокирован: {stats['blocked']}\n"
            f"Ошибки: {stats['bad_request'] + stats['error']}\n"
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Telegram Bot Broadcast Tool")
    parser.add_argument("--test", type=int, help="Telegram user ID for test preview", default=None)
    parser.add_argument("--file", type=str, help="Path to text file with message", default=None)
    parser.add_argument("--text", type=str, help="Message text (HTML formatted)", default=None)
    parser.add_argument("--photo", type=str, help="Path to photo file or Telegram file_id", default=None)
    parser.add_argument("--btn-text", type=str, help="Inline button title (plain text, max 64 chars, recommended 15-35 chars)", default=None)
    parser.add_argument("--btn-url", type=str, help="Inline button destination URL", default=None)
    parser.add_argument("--split", action="store_true", help="Force separate messages for photo and text")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt for broadcast")

    args = parser.parse_args()

    msg_text = args.text
    if args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            msg_text = f.read()

    if not msg_text:
        msg_text = DEFAULT_MESSAGE

    asyncio.run(run_broadcast(
        text=msg_text,
        photo_path=args.photo,
        button_text=args.btn_text,
        button_url=args.btn_url,
        test_user_id=args.test,
        force_split=args.split,
        auto_confirm=args.yes
    ))
