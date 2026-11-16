import asyncio
import logging
import math
from typing import Optional
from sqlalchemy import select
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from aiogram.enums import ParseMode

from src.core.config import settings
from src.db.base import AsyncSessionLocal
from src.db.models import User, BroadcastCampaign
from src.services.assessment import get_or_create_user
from src.services.broadcast_service import (
    get_or_create_draft,
    get_broadcast_by_id,
    get_all_broadcasts,
    delete_broadcast_by_id,
    send_test_to_admins,
    run_live_broadcast
)
from src.telegram.states import BroadcastFSM
from src.telegram.keyboards import (
    get_broadcast_main_menu_keyboard,
    get_broadcast_media_skip_keyboard,
    get_broadcast_button_skip_keyboard,
    get_broadcast_cancel_keyboard,
    get_broadcast_summary_keyboard,
    get_broadcast_confirm_launch_keyboard,
    get_broadcast_archive_keyboard,
    get_broadcast_archive_item_keyboard
)

logger = logging.getLogger("broadcast_handlers")
router = Router(name="broadcast")


async def is_superadmin(user_tg_id: int, username: Optional[str] = None) -> bool:
    """Verify if user is superadmin via DB flag or configured usernames/IDs."""
    if user_tg_id in settings.admin_ids_list:
        return True
    clean_username = username.lstrip("@").lower() if username else ""
    if clean_username and clean_username in settings.admin_usernames_list:
        return True

    async with AsyncSessionLocal() as db:
        stmt = select(User).where(User.telegram_user_id == user_tg_id)
        res = await db.execute(stmt)
        u = res.scalars().first()
        return bool(u and u.is_admin)


# ==========================================
# BROADCAST MENU & NAVIGATION
# ==========================================

@router.message(Command("broadcast"))
@router.callback_query(F.data == "admin:broadcast:menu")
async def show_broadcast_menu(event: Message | CallbackQuery, state: FSMContext):
    """Main dashboard for broadcast management."""
    await state.clear()
    user_id = event.from_user.id
    username = event.from_user.username

    if not await is_superadmin(user_id, username):
        msg = "⛔ <b>Доступ запрещен.</b> У вас нет прав суперадминистратора."
        if isinstance(event, CallbackQuery):
            await event.answer(msg, show_alert=True)
        else:
            await event.answer(msg, parse_mode="HTML")
        return

    text = (
        "📢 <b>УПРАВЛЕНИЕ РАССЫЛКАМИ SELFCODE</b>\n\n"
        "Здесь вы можете:\n"
        "• Создать рассылку (фото/медиа + текст + инлайн-кнопка);\n"
        "• Протестировать её отправкой <b>только админам</b>;\n"
        "• Отредактировать материалы или отправить <b>В ЭФИР</b> по всей базе;\n"
        "• Просматривать <b>архив рассылок</b> с возможностью редактирования и повтора.\n\n"
        "Выберите действие:"
    )

    markup = get_broadcast_main_menu_keyboard()
    if isinstance(event, CallbackQuery):
        await event.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
        await event.answer()
    else:
        await event.answer(text, parse_mode="HTML", reply_markup=markup)


# ==========================================
# STEP 1: MEDIA UPLOAD OR SKIP
# ==========================================

@router.callback_query(F.data == "broadcast:create")
async def start_broadcast_creation(callback: CallbackQuery, state: FSMContext):
    """Initiates step 1: Media collection."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    async with AsyncSessionLocal() as db:
        user = await get_or_create_user(
            db,
            telegram_user_id=callback.from_user.id,
            chat_id=callback.message.chat.id,
            username=callback.from_user.username
        )
        broadcast = await get_or_create_draft(db, user_id=user.id)

    await state.set_state(BroadcastFSM.waiting_for_media)
    await state.update_data(broadcast_id=broadcast.id)

    text = (
        "📷 <b>ШАГ 1 ИЗ 3: ЗАГРУЗКА МЕДИА</b>\n\n"
        "Отправьте фотографию, видео, анимацию (GIF) или документ для рассылки.\n\n"
        "Либо нажмите кнопку <b>«⏩ Без медиа»</b>, если сообщение будет только текстовым."
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=get_broadcast_media_skip_keyboard())
    await callback.answer()


@router.message(BroadcastFSM.waiting_for_media, F.photo | F.video | F.animation | F.document)
async def process_media_upload(message: Message, state: FSMContext):
    """Save uploaded media file_id and proceed to text."""
    data = await state.get_data()
    broadcast_id = data.get("broadcast_id")

    media_type = None
    media_file_id = None

    if message.photo:
        media_type = "photo"
        media_file_id = message.photo[-1].file_id
    elif message.video:
        media_type = "video"
        media_file_id = message.video.file_id
    elif message.animation:
        media_type = "animation"
        media_file_id = message.animation.file_id
    elif message.document:
        media_type = "document"
        media_file_id = message.document.file_id

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if broadcast:
            broadcast.media_type = media_type
            broadcast.media_file_id = media_file_id
            await db.commit()

    await state.set_state(BroadcastFSM.waiting_for_text)

    prompt = (
        "✅ <b>Медиафайл успешно загружен!</b>\n\n"
        "📝 <b>ШАГ 2 ИЗ 3: ТЕКСТ РАССЫЛКИ</b>\n\n"
        "Отправьте текст сообщения. Поддерживается форматирование:\n"
        "• <code>&lt;b&gt;жирный&lt;/b&gt;</code>\n"
        "• <code>&lt;i&gt;курсив&lt;/i&gt;</code>\n"
        "• <code>&lt;a href=\"https://...\"&gt;ссылка&lt;/a&gt;</code>\n"
        "• Эмодзи и переводы строк.\n\n"
        "<i>Совет: рекомендуемый размер текста с медиа — до 1024 символов (чтобы оно отправилось единой подписью к картинке/видео).</i>"
    )
    await message.answer(prompt, parse_mode="HTML", reply_markup=get_broadcast_cancel_keyboard())


@router.callback_query(BroadcastFSM.waiting_for_media, F.data == "broadcast:skip_media")
async def process_skip_media(callback: CallbackQuery, state: FSMContext):
    """Skip media step and proceed to text input."""
    data = await state.get_data()
    broadcast_id = data.get("broadcast_id")

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if broadcast:
            broadcast.media_type = None
            broadcast.media_file_id = None
            await db.commit()

    await state.set_state(BroadcastFSM.waiting_for_text)

    prompt = (
        "📝 <b>ШАГ 2 ИЗ 3: ТЕКСТ РАССЫЛКИ</b>\n\n"
        "Отправьте текст сообщения. Поддерживается форматирование:\n"
        "• <code>&lt;b&gt;жирный&lt;/b&gt;</code>\n"
        "• <code>&lt;i&gt;курсив&lt;/i&gt;</code>\n"
        "• <code>&lt;a href=\"https://...\"&gt;ссылка&lt;/a&gt;</code>\n"
        "• Эмодзи и переводы строк."
    )
    await callback.message.edit_text(prompt, parse_mode="HTML", reply_markup=get_broadcast_cancel_keyboard())
    await callback.answer()


# ==========================================
# STEP 2: TEXT INPUT
# ==========================================

@router.message(BroadcastFSM.waiting_for_text, F.text)
async def process_text_input(message: Message, state: FSMContext):
    """Save text input and proceed to inline button title."""
    data = await state.get_data()
    broadcast_id = data.get("broadcast_id")
    text_content = message.html_text or message.text

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if broadcast:
            broadcast.text = text_content
            await db.commit()

    await state.set_state(BroadcastFSM.waiting_for_button_title)

    prompt = (
        "✅ <b>Текст принят!</b>\n\n"
        "🔘 <b>ШАГ 3 ИЗ 3: ИНЛАЙН-КНОПКА (НАЗВАНИЕ)</b>\n\n"
        "Введите текст, который будет написан на кнопке (например: <code>Перейти на сайт 👉</code> или <code>Записаться на курс</code>).\n\n"
        "📏 <b>Лимиты и правила для названия кнопки:</b>\n"
        "• <b>Длина:</b> максимум <b>до 64 символов</b> (жесткое ограничение Telegram Bot API).\n"
        "• <b>Оптимум:</b> рекомендуем <b>15–35 символов</b>, чтобы название красиво помещалось на экранах любых смартфонов и не обрезалось троеточием <code>...</code>\n"
        "• <b>Символы:</b> разрешены любые буквы, цифры, знаки и эмодзи (👉, 🚀, 💎, 🔗).\n"
        "• <b>Форматирование:</b> только простой текст — HTML-теги (<code>&lt;b&gt;</code>, <code>&lt;a&gt;</code>) и переносы строк внутри кнопки не работают.\n\n"
        "Если кнопка не нужна, нажмите <b>«⏩ Без кнопки»</b>."
    )
    await message.answer(prompt, parse_mode="HTML", reply_markup=get_broadcast_button_skip_keyboard())


# ==========================================
# STEP 3: BUTTON TITLE & URL
# ==========================================

@router.message(BroadcastFSM.waiting_for_button_title, F.text)
async def process_button_title(message: Message, state: FSMContext):
    """Save button title with limits check and ask for URL."""
    btn_title = message.text.strip().replace("\n", " ")

    # Check Telegram API length limit (max 64 characters)
    if len(btn_title) > 64:
        warn = (
            f"⚠️ <b>Слишком длинное название кнопки ({len(btn_title)} символов)!</b>\n\n"
            "Максимальный лимит Telegram — <b>64 символа</b> (а для красивого отображения на смартфонах без обрезания рекомендуется <b>до 35 символов</b>).\n\n"
            "Пожалуйста, введите более короткое название для кнопки:"
        )
        await message.answer(warn, parse_mode="HTML", reply_markup=get_broadcast_button_skip_keyboard())
        return

    # Check for HTML tags
    if "<" in btn_title or ">" in btn_title:
        warn = (
            "⚠️ <b>В названии кнопки обнаружены теги!</b>\n\n"
            "Telegram не поддерживает HTML-разметку внутри кнопок. Название должно быть обычным текстом (эмодзи разрешены).\n\n"
            "Пожалуйста, отправьте название без символов <code>&lt;</code> и <code>&gt;</code>:"
        )
        await message.answer(warn, parse_mode="HTML", reply_markup=get_broadcast_button_skip_keyboard())
        return

    await state.update_data(button_text=btn_title)
    await state.set_state(BroadcastFSM.waiting_for_button_url)

    prompt = (
        f"✅ Название кнопки: <b>{btn_title}</b> (длина: {len(btn_title)} симв.)\n\n"
        "🔗 <b>ССЫЛКА ДЛЯ КНОПКИ</b>\n\n"
        "Отправьте ссылку (URL), которая будет открываться при нажатии на кнопку.\n"
        "Например: <code>https://t.me/astihakun</code> или <code>https://selfcode.me</code>"
    )
    await message.answer(prompt, parse_mode="HTML", reply_markup=get_broadcast_cancel_keyboard())


@router.callback_query(BroadcastFSM.waiting_for_button_title, F.data == "broadcast:skip_button")
async def process_skip_button(callback: CallbackQuery, state: FSMContext):
    """Skip inline button and show summary."""
    data = await state.get_data()
    broadcast_id = data.get("broadcast_id")

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if broadcast:
            broadcast.button_text = None
            broadcast.button_url = None
            await db.commit()

    await state.clear()
    await show_broadcast_summary(callback.message, broadcast_id, edit_message=True)
    await callback.answer()


@router.message(BroadcastFSM.waiting_for_button_url, F.text)
async def process_button_url(message: Message, state: FSMContext):
    """Validate button URL and show summary."""
    url = message.text.strip()
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("tg://")):
        await message.answer(
            "⚠️ <b>Некорректная ссылка!</b>\n"
            "Ссылка должна начинаться с <code>https://</code>, <code>http://</code> или <code>tg://</code>.\n"
            "Пожалуйста, отправьте корректную ссылку:",
            parse_mode="HTML",
            reply_markup=get_broadcast_cancel_keyboard()
        )
        return

    data = await state.get_data()
    broadcast_id = data.get("broadcast_id")
    btn_text = data.get("button_text")

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if broadcast:
            broadcast.button_text = btn_text
            broadcast.button_url = url
            await db.commit()

    await state.clear()
    await show_broadcast_summary(message, broadcast_id, edit_message=False)


# ==========================================
# SUMMARY & CONTROL CARD
# ==========================================

async def show_broadcast_summary(message: Message, broadcast_id: str, edit_message: bool = False):
    """Render summary card with action controls."""
    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if not broadcast:
            await message.answer("❌ Рассылка не найдена.")
            return

    media_info = f"Да ({broadcast.media_type})" if broadcast.media_type else "Нет"
    btn_info = f"«{broadcast.button_text}» ➡️ {broadcast.button_url}" if broadcast.button_text else "Нет"

    summary_text = (
        "📋 <b>МАТЕРИАЛЫ РАССЫЛКИ ГОТОВЫ!</b>\n\n"
        f"• <b>Медиафайл:</b> {media_info}\n"
        f"• <b>Длина текста:</b> {len(broadcast.text)} символов\n"
        f"• <b>Инлайн-кнопка:</b> {btn_info}\n"
        f"• <b>Статус:</b> {broadcast.status}\n\n"
        "Нажмите <b>«🧪 ТЕСТ»</b>, чтобы отправить тестовое сообщение <b>ТОЛЬКО администраторам</b> для проверки.\n"
        "Под тестовым сообщением вы сможете отредактировать данные или запустить рассылку в эфир."
    )

    markup = get_broadcast_summary_keyboard(broadcast_id)
    if edit_message:
        await message.edit_text(summary_text, parse_mode="HTML", reply_markup=markup)
    else:
        await message.answer(summary_text, parse_mode="HTML", reply_markup=markup)


# ==========================================
# ACTIONS: TEST, EDIT, LIVE LAUNCH, DELETE
# ==========================================

@router.callback_query(F.data.startswith("broadcast:test:"))
async def cb_broadcast_test(callback: CallbackQuery):
    """Execute test sending strictly to admins."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    broadcast_id = callback.data.split(":")[2]

    async with AsyncSessionLocal() as db:
        broadcast = await get_broadcast_by_id(db, broadcast_id)
        if not broadcast:
            await callback.answer("❌ Рассылка не найдена", show_alert=True)
            return

        total_admins, success_count = await send_test_to_admins(
            bot=callback.bot,
            db=db,
            broadcast=broadcast,
            initiator_chat_id=callback.message.chat.id
        )

    await callback.answer("✅ Тестовое сообщение отправлено администраторам!", show_alert=True)
    await callback.message.answer(
        f"🧪 <b>Тестовое сообщение успешно отправлено администраторам ({success_count}/{total_admins})!</b>\n\n"
        "Проверьте отображение выше. Прямо под сообщением находятся кнопки:\n"
        "• <b>✏️ Редактировать</b> — изменить медиа, текст или кнопку;\n"
        "• <b>🚀 В ЭФИР</b> — отправить по всем пользователям;\n"
        "• <b>🗑 УДАЛИТЬ</b> — удалить материалы рассылки.",
        parse_mode="HTML"
    )


@router.callback_query(F.data.startswith("broadcast:edit:"))
async def cb_broadcast_edit(callback: CallbackQuery, state: FSMContext):
    """Re-run the creation flow to update existing broadcast data."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    broadcast_id = callback.data.split(":")[2]
    await state.clear()
    await state.set_state(BroadcastFSM.waiting_for_media)
    await state.update_data(broadcast_id=broadcast_id)

    prompt = (
        "✏️ <b>РЕДАКТИРОВАНИЕ РАССЫЛКИ (ЗАМЕНА ДАННЫХ)</b>\n\n"
        "Шаг 1 из 3: Отправьте новое фото/видео/медиа или нажмите <b>«⏩ Без медиа»</b>:"
    )
    await callback.message.answer(prompt, parse_mode="HTML", reply_markup=get_broadcast_media_skip_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("broadcast:confirm_launch:"))
async def cb_broadcast_confirm_launch(callback: CallbackQuery):
    """Confirmation prompt before mass broadcasting."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    broadcast_id = callback.data.split(":")[2]

    async with AsyncSessionLocal() as db:
        stmt = select(User).where(User.deleted_at.is_(None))
        res = await db.execute(stmt)
        users = res.scalars().all()
        total_users = len(users)

    prompt = (
        "⚠️ <b>ПОДТВЕРЖДЕНИЕ ЗАПУСКА В ЭФИР</b>\n\n"
        f"Вы собираетесь отправить эту рассылку <b>всем активным пользователям</b> (всего ~<b>{total_users}</b> чел.).\n\n"
        "Рассылка будет выполнена в фоновом режиме с безопасным соблюдением лимитов Telegram.\n"
        "Вы действительно хотите запустить рассылку сейчас?"
    )
    await callback.message.answer(
        prompt,
        parse_mode="HTML",
        reply_markup=get_broadcast_confirm_launch_keyboard(broadcast_id)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("broadcast:launch:"))
async def cb_broadcast_launch(callback: CallbackQuery):
    """Start background live broadcast."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    broadcast_id = callback.data.split(":")[2]

    # Run in background asyncio task
    asyncio.create_task(run_live_broadcast(
        bot=callback.bot,
        broadcast_id=broadcast_id,
        initiator_chat_id=callback.message.chat.id
    ))

    text = (
        "🚀 <b>РАССЫЛКА ЗАПУЩЕНА В ЭФИР!</b>\n\n"
        "Отправка сообщений выполняется в фоновом режиме.\n"
        "Сразу после доставки всем пользователям вам придёт подробный отчёт со статистикой."
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=get_broadcast_main_menu_keyboard())
    await callback.answer("🚀 Рассылка запущена!")


@router.callback_query(F.data.startswith("broadcast:delete:"))
async def cb_broadcast_delete(callback: CallbackQuery, state: FSMContext):
    """Delete broadcast materials."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    await state.clear()
    broadcast_id = callback.data.split(":")[2]

    async with AsyncSessionLocal() as db:
        deleted = await delete_broadcast_by_id(db, broadcast_id)

    if deleted:
        msg = "🗑 <b>Материалы рассылки успешно удалены.</b>"
    else:
        msg = "⚠️ Рассылка не найдена или уже удалена."

    await callback.message.edit_text(msg, parse_mode="HTML", reply_markup=get_broadcast_main_menu_keyboard())
    await callback.answer("Удалено")


@router.callback_query(F.data == "broadcast:cancel")
async def cb_broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    """Cancel creation/editing and return to broadcast menu."""
    await state.clear()
    await show_broadcast_menu(callback, state)


# ==========================================
# ARCHIVE: LIST & ITEM DETAILS
# ==========================================

@router.callback_query(F.data.startswith("broadcast:archive"))
async def cb_broadcast_archive(callback: CallbackQuery):
    """Show paginated archive of broadcasts."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
    page_size = 5

    async with AsyncSessionLocal() as db:
        broadcasts, total = await get_all_broadcasts(db, page=page, page_size=page_size)

    if not broadcasts:
        text = (
            "🗄 <b>АРХИВ РАССЫЛОК ПУСТ</b>\n\n"
            "Вы пока не создавали ни одной рассылки."
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=get_broadcast_main_menu_keyboard())
        await callback.answer()
        return

    total_pages = max(1, math.ceil(total / page_size))
    text = (
        f"🗄 <b>АРХИВ РАССЫЛОК (Всего: {total})</b>\n\n"
        "🟢 — Отправлена в эфир\n"
        "🟡 — Черновик\n"
        "🔵 — В процессе отправки\n\n"
        "Нажмите на нужную рассылку для просмотра, редактирования или повторной отправки:"
    )

    markup = get_broadcast_archive_keyboard(broadcasts, page=page, total_pages=total_pages)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    await callback.answer()


@router.callback_query(F.data.startswith("broadcast:view:"))
async def cb_broadcast_view_item(callback: CallbackQuery):
    """View details of a specific broadcast from archive."""
    if not await is_superadmin(callback.from_user.id, callback.from_user.username):
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    broadcast_id = callback.data.split(":")[2]

    async with AsyncSessionLocal() as db:
        b = await get_broadcast_by_id(db, broadcast_id)
        if not b:
            await callback.answer("❌ Рассылка не найдена", show_alert=True)
            return

    created_str = b.created_at.strftime("%d.%m.%Y %H:%M") if b.created_at else "—"
    sent_str = b.sent_at.strftime("%d.%m.%Y %H:%M") if b.sent_at else "Не отправлялась"
    media_info = f"Да ({b.media_type})" if b.media_type else "Нет"
    btn_info = f"«{b.button_text}» ({b.button_url})" if b.button_text else "Нет"

    status_badge = "🟢 Отправлена" if b.status == "SENT" else ("🔵 В процессе" if b.status == "IN_PROGRESS" else "🟡 Черновик")

    text = (
        "📄 <b>КАРТОЧКА РАССЫЛКИ ИЗ АРХИВА</b>\n\n"
        f"• <b>Статус:</b> {status_badge}\n"
        f"• <b>Создана:</b> {created_str}\n"
        f"• <b>Отправлена в эфир:</b> {sent_str}\n"
        f"• <b>Медиа:</b> {media_info}\n"
        f"• <b>Инлайн-кнопка:</b> {btn_info}\n"
        f"• <b>Получателей:</b> {b.recipients_count}\n"
        f"• <b>Успешно доставлено:</b> {b.success_count}\n\n"
        f"<b>Текст сообщения:</b>\n\n{b.text}"
    )

    markup = get_broadcast_archive_item_keyboard(b.id)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=markup)
    await callback.answer()
