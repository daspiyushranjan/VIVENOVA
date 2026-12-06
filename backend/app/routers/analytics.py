from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import User
from app.routers.deps import require_admin
from app.services.analytics import compute_analytics

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/analytics")
def get_analytics(
    range: str = Query("7d", pattern="^(today|7d|30d)$"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Returns real-time computed KPI metrics and breakdowns for the admin Analytics tab."""
    return compute_analytics(db, range_key=range)
