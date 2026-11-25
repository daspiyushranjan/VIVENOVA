from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import User, AgentPolicyConfig
from app.schemas.api_schemas import UpdatePolicyRequest
from app.services.state_service import build_state
from app.routers.deps import require_admin

router = APIRouter(prefix="/api/policy", tags=["policy"])

@router.put("")
def update_policy(
    payload: UpdatePolicyRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    cfg = db.query(AgentPolicyConfig).first()
    if not cfg:
        cfg = AgentPolicyConfig(id=1)
        db.add(cfg)

    if payload.autoDeployEnabled is not None:
        cfg.auto_deploy_enabled = payload.autoDeployEnabled
    if payload.autoRefundLimitInr is not None:
        cfg.auto_refund_limit_inr = payload.autoRefundLimitInr
    if payload.thinkingLevel is not None:
        cfg.thinking_level = payload.thinkingLevel
    if payload.brandVoice is not None:
        cfg.brand_voice = payload.brandVoice
    if payload.escalationRules is not None:
        cfg.escalation_rules = payload.escalationRules

    db.commit()

    return {"state": build_state(user, db)}
