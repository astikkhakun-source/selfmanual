import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from src.db.base import Base
from src.db.models import User, BroadcastCampaign
from src.services.broadcast_service import (
    get_or_create_draft,
    get_broadcast_by_id,
    get_all_broadcasts,
    delete_broadcast_by_id
)


async def _get_test_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sm = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return sm()


@pytest.mark.asyncio
async def test_broadcast_crud_and_archive():
    session = await _get_test_session()
    async with session:
        # 1. Create a dummy admin user
        admin = User(
            telegram_user_id=999999,
            chat_id=999999,
            username="admin_tester",
            is_admin=True
        )
        session.add(admin)
        await session.commit()
        await session.refresh(admin)

        # 2. Create draft
        draft = await get_or_create_draft(session, user_id=admin.id)
        assert draft.id is not None
        assert draft.status == "DRAFT"

        # 3. Update broadcast content
        draft.media_type = "photo"
        draft.media_file_id = "AgACAgIAAxkDAAIC_test"
        draft.text = "<b>Привет!</b> Это тестовая рассылка."
        draft.button_text = "Перейти"
        draft.button_url = "https://example.com"
        draft.status = "SENT"
        draft.recipients_count = 100
        draft.success_count = 95
        await session.commit()

        # 4. Retrieve by ID
        b = await get_broadcast_by_id(session, draft.id)
        assert b is not None
        assert b.media_type == "photo"
        assert b.button_text == "Перейти"
        assert b.recipients_count == 100

        # 5. Retrieve archive list
        broadcasts, total = await get_all_broadcasts(session, page=1, page_size=10)
        assert total == 1
        assert len(broadcasts) == 1
        assert broadcasts[0].id == draft.id

        # 6. Delete broadcast
        deleted = await delete_broadcast_by_id(session, draft.id)
        assert deleted is True

        b_deleted = await get_broadcast_by_id(session, draft.id)
        assert b_deleted is None
