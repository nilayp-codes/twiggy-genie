"""The cart over REST. Every rule (allergen, diet, closed, one restaurant) is in services/cart.py."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.routes.deps import get_current_user
from app.schemas import AddItemRequest, CartView, UpdateItemRequest
from app.services import cart as cart_service

router = APIRouter(prefix="/api/cart")


@router.get("")
def view(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> CartView:
    return cart_service.view_cart(db, user)


@router.post("/items")
def add_item(body: AddItemRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> CartView:
    return cart_service.add_to_cart(db, user, body.dish_id, qty=body.qty, replace_cart=body.replace_cart)


@router.patch("/items/{dish_id}")
def update_item(
    dish_id: str, body: UpdateItemRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> CartView:
    return cart_service.update_cart_item(db, user, dish_id, body.qty)


@router.delete("/items/{dish_id}")
def remove_item(dish_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> CartView:
    return cart_service.update_cart_item(db, user, dish_id, 0)
