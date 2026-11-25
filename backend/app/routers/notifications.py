from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import User, AdminNotification
from app.services.state_service import build_state
from app.routers.deps import require_admin

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

@router.post("/{notif_id}/read")
def mark_read(
    notif_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    notif = db.query(AdminNotification).filter(AdminNotification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found.")

    notif.read = True
    db.commit()

    return {"state": build_state(user, db)}

@router.post("/read-all")
def mark_all_read(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    db.query(AdminNotification).update({"read": True})
    db.commit()

    return {"state": build_state(user, db)}
