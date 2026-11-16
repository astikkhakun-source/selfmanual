from typing import Dict, Any, Optional
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)


def get_likert_keyboard(q_id: str, client_event_id: str, show_back: bool = False) -> InlineKeyboardMarkup:
    """
    Build 1..7 Likert Inline Keyboard for question.
    Format: ans:{q_id}:{score}:{client_event_id}
    """
    buttons = []
    row = []
    for score in range(1, 8):
        row.append(
            InlineKeyboardButton(
                text=str(score),
                callback_data=f"ans:{q_id}:{score}:{client_event_id}"
            )
        )
    buttons.append(row)

    if show_back:
        buttons.append([
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data="step_back"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_vfc_keyboard(vfc_id: str, vfc_data: Dict[str, str], client_event_id: str, show_back: bool = False) -> InlineKeyboardMarkup:
    """
    Build 2-option VFC forced-choice keyboard with randomized left/right presentation per session.
    Format: vfc:{vfc_id}:{selected_value}:{client_event_id}
    """
    opt_a = (vfc_data["value_a"], "Выбрать вариант А")
    opt_b = (vfc_data["value_b"], "Выбрать вариант Б")

    options = [opt_a, opt_b]
    # Deterministic or randomized shuffle per client_event_id
    if hash(client_event_id) % 2 == 1:
        options = [opt_b, opt_a]

    buttons = [
        [InlineKeyboardButton(text=f"{options[0][1]}", callback_data=f"vfc:{vfc_id}:{options[0][0]}:{client_event_id}")],
        [InlineKeyboardButton(text=f"{options[1][1]}", callback_data=f"vfc:{vfc_id}:{options[1][0]}:{client_event_id}")]
    ]

    if show_back:
        buttons.append([
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data="step_back"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_paywall_keyboard(payment_url: str) -> InlineKeyboardMarkup:
    """Paywall checkout keyboard."""
    buttons = [
        [InlineKeyboardButton(text="💳 ПОЛУЧИТЬ SELFCODE", url=payment_url)],
        [InlineKeyboardButton(text="🎟 Ввести промокод", callback_data="prompt_promo")],
        [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data="check_payment")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_consultation_discount_keyboard() -> InlineKeyboardMarkup:
    """Keyboard for claiming 20% consultation discount."""
    buttons = [
        [InlineKeyboardButton(text="🎁 Записаться со скидкой 20% (SELFCODE)", callback_data="claim_consultation_discount")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)



def get_consent_keyboard() -> InlineKeyboardMarkup:
    """Consent agreement keyboard."""
    buttons = [
        [InlineKeyboardButton(text="🚀 Начать диагностику CORE", callback_data="accept_consent")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_admin_paywall_keyboard(payment_url: str) -> InlineKeyboardMarkup:
    """Paywall keyboard for Admin users with direct bypass option."""
    buttons = [
        [InlineKeyboardButton(text="🚀 ПЕРЕЙТИ К ЭТАПУ 2: DEEP (АДМИН-ДОСТУП)", callback_data="admin_start_deep")],
        [InlineKeyboardButton(text="💳 Тестовая ссылка на оплату", url=payment_url)]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_main_reply_keyboard(is_admin: bool = False, show_pay_button: bool = False) -> ReplyKeyboardMarkup:
    """Persistent bottom ReplyKeyboard with optional Pay button and Admin button."""
    keyboard = [
        [KeyboardButton(text="▶️ Продолжить диагностику"), KeyboardButton(text="📊 Мой прогресс")],
        [KeyboardButton(text="❓ О системе"), KeyboardButton(text="🔄 Начать заново")]
    ]
    if show_pay_button:
        keyboard.insert(0, [KeyboardButton(text="💳 Оплатить полный доступ (DEEP)")])
    if is_admin:
        keyboard.append([KeyboardButton(text="👑 Админ-панель")])
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def get_admin_dashboard_keyboard(forwarding_enabled: bool = True) -> InlineKeyboardMarkup:
    """Inline control dashboard for admins."""
    fwd_status = "🟢 ВКЛ" if forwarding_enabled else "🔴 ВЫКЛ"
    buttons = [
        [InlineKeyboardButton(text="📢 Рассылка по пользователям", callback_data="admin:broadcast:menu")],
        [InlineKeyboardButton(text=f"📫 Дублирование отчётов: {fwd_status}", callback_data="admin:toggle_forwarding")],
        [InlineKeyboardButton(text="🎟 Управление промокодами", callback_data="admin:promos")],
        [InlineKeyboardButton(text="📊 Статистика системы", callback_data="admin:stats")],
        [InlineKeyboardButton(text="📚 Просмотр банка вопросов", callback_data="admin:questions:CORE:1")],
        [InlineKeyboardButton(text="🔓 Выдать доступ пользователю", callback_data="admin:grant_prompt")],
        [InlineKeyboardButton(text="🚀 Запустить этап DEEP", callback_data="admin_start_deep")],
        [InlineKeyboardButton(text="⏩ Сгенерировать FULL отчет (тест)", callback_data="admin_fastforward")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ==========================================
# SUPERADMIN BROADCAST KEYBOARDS
# ==========================================

def get_broadcast_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Broadcast manager main menu."""
    buttons = [
        [InlineKeyboardButton(text="➕ Создать новую рассылку", callback_data="broadcast:create")],
        [InlineKeyboardButton(text="🗄 Архив рассылок", callback_data="broadcast:archive:1")],
        [InlineKeyboardButton(text="🔙 В главное админ-меню", callback_data="admin:menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_media_skip_keyboard() -> InlineKeyboardMarkup:
    """Step 1: Skip media button or cancel."""
    buttons = [
        [InlineKeyboardButton(text="⏩ Без медиа (только текст)", callback_data="broadcast:skip_media")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast:cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_button_skip_keyboard() -> InlineKeyboardMarkup:
    """Step 3: Skip button or cancel."""
    buttons = [
        [InlineKeyboardButton(text="⏩ Без кнопки", callback_data="broadcast:skip_button")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast:cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_cancel_keyboard() -> InlineKeyboardMarkup:
    """Cancel button for text/URL input."""
    buttons = [
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast:cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_summary_keyboard(broadcast_id: str) -> InlineKeyboardMarkup:
    """Summary keyboard after info collection."""
    buttons = [
        [InlineKeyboardButton(text="🧪 ТЕСТ (отправить админам)", callback_data=f"broadcast:test:{broadcast_id}")],
        [
            InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"broadcast:edit:{broadcast_id}"),
            InlineKeyboardButton(text="🚀 В ЭФИР", callback_data=f"broadcast:confirm_launch:{broadcast_id}")
        ],
        [InlineKeyboardButton(text="🗑 УДАЛИТЬ", callback_data=f"broadcast:delete:{broadcast_id}")],
        [InlineKeyboardButton(text="🔙 В меню рассылок", callback_data="admin:broadcast:menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_test_action_keyboard(
    broadcast_id: str,
    button_text: Optional[str] = None,
    button_url: Optional[str] = None
) -> InlineKeyboardMarkup:
    """
    Inline keyboard placed directly under TEST message sent to admins.
    Shows the user's inline button (if present), followed by Edit, Go Live, and Delete controls.
    """
    buttons = []
    if button_text and button_url:
        buttons.append([InlineKeyboardButton(text=button_text, url=button_url)])
    
    buttons.append([
        InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"broadcast:edit:{broadcast_id}"),
        InlineKeyboardButton(text="🚀 В ЭФИР", callback_data=f"broadcast:confirm_launch:{broadcast_id}")
    ])
    buttons.append([
        InlineKeyboardButton(text="🗑 УДАЛИТЬ", callback_data=f"broadcast:delete:{broadcast_id}")
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_confirm_launch_keyboard(broadcast_id: str) -> InlineKeyboardMarkup:
    """Confirmation modal before live mass broadcast."""
    buttons = [
        [InlineKeyboardButton(text="🚀 ДА, ЗАПУСТИТЬ В ЭФИР!", callback_data=f"broadcast:launch:{broadcast_id}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"broadcast:view:{broadcast_id}")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_archive_keyboard(broadcasts: list, page: int = 1, total_pages: int = 1) -> InlineKeyboardMarkup:
    """List of broadcasts in archive with pagination."""
    buttons = []
    for b in broadcasts:
        if b.status == "SENT":
            status_icon = "🟢"
            status_text = "Отправлена"
        elif b.status == "IN_PROGRESS":
            status_icon = "🔵"
            status_text = "В эфире"
        else:
            status_icon = "🟡"
            status_text = "Черновик"
        
        date_str = b.created_at.strftime("%d.%m %H:%M") if b.created_at else ""
        preview_text = (b.text or "").replace("\n", " ")[:20]
        label = f"{status_icon} [{date_str}] {status_text} | {preview_text}..."
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"broadcast:view:{b.id}")])

    # Pagination row
    if total_pages > 1:
        nav_row = []
        if page > 1:
            nav_row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"broadcast:archive:{page-1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="noop"))
        if page < total_pages:
            nav_row.append(InlineKeyboardButton(text="Вперёд ➡️", callback_data=f"broadcast:archive:{page+1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="➕ Создать новую рассылку", callback_data="broadcast:create")])
    buttons.append([InlineKeyboardButton(text="🔙 В меню рассылок", callback_data="admin:broadcast:menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_broadcast_archive_item_keyboard(broadcast_id: str) -> InlineKeyboardMarkup:
    """Item details view inside archive."""
    buttons = [
        [InlineKeyboardButton(text="🧪 ТЕСТ (отправить админам)", callback_data=f"broadcast:test:{broadcast_id}")],
        [
            InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"broadcast:edit:{broadcast_id}"),
            InlineKeyboardButton(text="🚀 Повторить рассылку (В ЭФИР)", callback_data=f"broadcast:confirm_launch:{broadcast_id}")
        ],
        [InlineKeyboardButton(text="🗑 Удалить из архива", callback_data=f"broadcast:delete:{broadcast_id}")],
        [InlineKeyboardButton(text="🔙 Назад в архив", callback_data="broadcast:archive:1")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)



def get_promo_menu_keyboard() -> InlineKeyboardMarkup:
    """Promo code admin management menu."""
    buttons = [
        [InlineKeyboardButton(text="➕ Создать промокод", callback_data="admin:promo:create")],
        [InlineKeyboardButton(text="📋 Список промокодов", callback_data="admin:promo:list")],
        [InlineKeyboardButton(text="🔙 В главное админ-меню", callback_data="admin:menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_promo_uses_keyboard() -> InlineKeyboardMarkup:
    """Preset choices for promo max usages."""
    buttons = [
        [
            InlineKeyboardButton(text="1 шт", callback_data="promo_uses:1"),
            InlineKeyboardButton(text="5 шт", callback_data="promo_uses:5"),
            InlineKeyboardButton(text="10 шт", callback_data="promo_uses:10")
        ],
        [
            InlineKeyboardButton(text="50 шт", callback_data="promo_uses:50"),
            InlineKeyboardButton(text="100 шт", callback_data="promo_uses:100"),
            InlineKeyboardButton(text="✏️ Ввести число", callback_data="promo_uses:custom")
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="admin:promos")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_promo_duration_keyboard() -> InlineKeyboardMarkup:
    """Preset choices for promo duration."""
    buttons = [
        [
            InlineKeyboardButton(text="1 день", callback_data="promo_dur:1"),
            InlineKeyboardButton(text="3 дня", callback_data="promo_dur:3"),
            InlineKeyboardButton(text="7 дней", callback_data="promo_dur:7")
        ],
        [
            InlineKeyboardButton(text="30 дней", callback_data="promo_dur:30"),
            InlineKeyboardButton(text="♾️ Без ограничений", callback_data="promo_dur:0")
        ],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="admin:promos")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_promo_list_keyboard(promos: list) -> InlineKeyboardMarkup:
    """List of promo codes with status toggle buttons."""
    buttons = []
    for p in promos:
        status_icon = "🟢" if p.is_active else "🔴"
        action = "Деактивировать" if p.is_active else "Активировать"
        uses = f"{p.used_count}/{p.max_uses}"
        buttons.append([
            InlineKeyboardButton(
                text=f"{status_icon} {p.code} ({uses}) — {action}",
                callback_data=f"admin:promo:toggle:{p.id}"
            )
        ])
    buttons.append([InlineKeyboardButton(text="➕ Создать ещё", callback_data="admin:promo:create")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад в меню промокодов", callback_data="admin:promos")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_admin_questions_nav_keyboard(phase: str, page: int, total_pages: int) -> InlineKeyboardMarkup:
    """Navigation keyboard for question bank browser."""
    buttons = []
    
    # Phase selector row
    phase_row = [
        InlineKeyboardButton(text="CORE" + (" ✅" if phase == "CORE" else ""), callback_data="admin:questions:CORE:1"),
        InlineKeyboardButton(text="DEEP" + (" ✅" if phase == "DEEP" else ""), callback_data="admin:questions:DEEP:1"),
        InlineKeyboardButton(text="VFC" + (" ✅" if phase == "VFC" else ""), callback_data="admin:questions:VFC:1"),
    ]
    buttons.append(phase_row)

    # Page nav row
    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"admin:questions:{phase}:{page-1}"))
    nav_row.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="noop"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton(text="Вперёд ➡️", callback_data=f"admin:questions:{phase}:{page+1}"))
    buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="🔙 Назад в меню админа", callback_data="admin:menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)



def get_restart_confirm_keyboard() -> InlineKeyboardMarkup:
    """Inline confirmation for restarting assessment."""
    buttons = [
        [
            InlineKeyboardButton(text="⚠️ Да, сбросить и начать заново", callback_data="confirm_restart"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_restart")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_about_system_keyboard() -> InlineKeyboardMarkup:
    """Inline keyboard for 'About system' with Support button."""
    buttons = [
        [InlineKeyboardButton(text="💬 Написать в поддержку", callback_data="open_support_dialog")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_cancel_support_keyboard() -> InlineKeyboardMarkup:
    """Inline cancel keyboard for support message input."""
    buttons = [
        [InlineKeyboardButton(text="❌ Отменить обращение", callback_data="cancel_support_dialog")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_admin_reply_support_keyboard(user_tg_id: int) -> InlineKeyboardMarkup:
    """Admin inline keyboard to reply to a user support message."""
    buttons = [
        [InlineKeyboardButton(text="💬 Ответить пользователю", callback_data=f"admin_reply_user:{user_tg_id}")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_cancel_admin_reply_keyboard() -> InlineKeyboardMarkup:
    """Inline cancel keyboard for admin reply input."""
    buttons = [
        [InlineKeyboardButton(text="❌ Отменить ответ", callback_data="cancel_admin_reply")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


