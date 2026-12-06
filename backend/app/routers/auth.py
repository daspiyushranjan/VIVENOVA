import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import User, Customer, utc_now
from app.services.auth_service import hash_password, verify_password, create_access_token
from app.services.state_service import build_state
from app.services.rate_limit import rate_limiter, client_ip
from app.schemas.api_schemas import LoginRequest, RegisterRequest
from app.routers.deps import require_auth

router = APIRouter(prefix="/api/auth", tags=["auth"])

def serialize_user(user: User) -> dict:
    # Admin and Agent both map to admin in the frontend role type
    frontend_role = "admin" if user.role in ["admin", "agent"] else "customer"
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": frontend_role,
        "customerId": user.customer_id
    }

@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    rate_limiter.check(f"login:{client_ip(request)}", max_requests=25, window_seconds=60)
    email_clean = payload.email.strip().lower()
    user = db.query(User).filter(User.email.ilike(email_clean)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    token_data = {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "customerId": user.customer_id
    }
    token = create_access_token(token_data)
    user_dict = serialize_user(user)
    state = build_state(user, db)

    return {
        "token": token,
        "user": user_dict,
        "state": state
    }

@router.post("/register")
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    rate_limiter.check(f"register:{client_ip(request)}", max_requests=10, window_seconds=60)
    email_clean = payload.email.strip().lower()
    existing = db.query(User).filter(User.email.ilike(email_clean)).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists."
        )

    cust_id = f"CUS-{uuid.uuid4().hex[:6].upper()}"
    user_id = f"USR-{uuid.uuid4().hex[:8].upper()}"

    new_cust = Customer(
        id=cust_id,
        name=payload.name.strip(),
        email=email_clean,
        segment="New",
        orders_count=0,
        lifetime_value_inr=0,
        last_order_label="None",
        address=payload.address.strip() if payload.address else "",
        created_at=utc_now()
    )
    db.add(new_cust)

    new_user = User(
        id=user_id,
        name=payload.name.strip(),
        email=email_clean,
        password_hash=hash_password(payload.password),
        role="customer",
        customer_id=cust_id,
        created_at=utc_now()
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    token_data = {
        "id": new_user.id,
        "name": new_user.name,
        "email": new_user.email,
        "role": "customer",
        "customerId": cust_id
    }
    token = create_access_token(token_data)
    user_dict = serialize_user(new_user)
    state = build_state(new_user, db)

    return {
        "token": token,
        "user": user_dict,
        "state": state
    }

@router.get("/me")
def get_me(user: User = Depends(require_auth)):
    return {
        "user": serialize_user(user)
    }
