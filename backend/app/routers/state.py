from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.models.entities import User
from app.services.state_service import build_state
from app.routers.deps import get_current_user, require_admin
from app.routers.auth import serialize_user
from data.seed_data import seed

router = APIRouter(prefix="/api", tags=["state"])

@router.get("/state")
def get_state(
    user: User | None = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_dict = serialize_user(user) if user else None
    state = build_state(user, db)
    return {
        "user": user_dict,
        "state": state
    }

@router.post("/reset-demo")
def reset_demo(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    if not settings.DEMO_MODE:
        raise HTTPException(
            status_code=403,
            detail="Demo reset is disabled when DEMO_MODE is false."
        )
    seed()
    # Re-fetch user in new session
    refreshed_user = db.query(User).filter(User.id == user.id).first()
    state = build_state(refreshed_user, db)
    return {
        "state": state
    }
