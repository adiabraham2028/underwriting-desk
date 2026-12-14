import uuid
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from models.deal import Deal
from models.user import User
from routers.auth import get_tenant_id

DEAL_NOT_FOUND_DETAIL = "Deal not found"


async def get_owned_deal(deal_id: uuid.UUID, current_user: User, db: AsyncSession) -> Deal:
    deal = await db.get(Deal, deal_id)
    if deal is None or deal.created_by != get_tenant_id(current_user):
        raise HTTPException(status_code=404, detail=DEAL_NOT_FOUND_DETAIL)
    return deal
