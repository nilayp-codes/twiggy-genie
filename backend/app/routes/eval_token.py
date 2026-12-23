"""POST /api/eval/token: fresh user with the given profile (hard contract, CLAUDE.md)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import create_token
from app.cities import CITY_CENTRES
from app.db import get_db
from app.models import User
from app.routes.deps import limit_eval_token
from app.schemas import EvalTokenRequest, EvalTokenResponse

router = APIRouter()


@router.post("/api/eval/token", dependencies=[Depends(limit_eval_token)])
def eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    lat, lng = CITY_CENTRES[body.city]
    uid = str(uuid.uuid4())
    user = User(
        id=uid,
        email=f"eval-{uid}@eval.twiggy.invalid",
        name="Eval User",
        city=body.city,
        address_text=f"Eval address, {body.city}",
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=body.allergens,
        default_budget=body.budget,
        is_eval=True,
    )
    db.add(user)
    db.commit()
    return EvalTokenResponse(token=create_token(uid))
