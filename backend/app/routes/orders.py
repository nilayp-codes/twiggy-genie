"""Preview, place, list, track and cancel. Placing needs a confirmation id, exactly like MCP."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.routes.deps import get_current_user
from app.schemas import OrderHistoryItem, OrderView, PlaceOrderRequest, PreviewResult, UsualCardResult
from app.services import confirmation, orders, reorder

router = APIRouter(prefix="/api/orders")


@router.post("/preview")
def preview(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> PreviewResult:
    return confirmation.preview_order(db, user)


@router.post("", status_code=201)
def place(body: PlaceOrderRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> OrderView:
    return orders.place_order(db, user, body.confirmation_id or "", confirm_high_value=body.confirm_high_value)


@router.get("")
def history(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[OrderHistoryItem]:
    return orders.list_orders(db, user)


# Above "/{order_id}", or "usual" would be read as an order id.
@router.get("/usual")
def usual(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> UsualCardResult:
    return UsualCardResult(card=reorder.usual_card(db, user))


@router.get("/{order_id}")
def track(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> OrderView:
    return orders.track_order(db, user, order_id)


@router.post("/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> OrderView:
    return orders.cancel_order(db, user, order_id)
