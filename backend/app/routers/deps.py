from fastapi import Depends, HTTPException, status, Header
from sqlalchemy.orm import Session
from typing import Optional
from app.database import get_db
from app.models.entities import User
from app.services.auth_service import decode_access_token

def get_current_user(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> Optional[User]:
    if not authorization:
        return None
    token = authorization
    if token.startswith("Bearer "):
        token = token[7:].strip()
    
    payload = decode_access_token(token)
    if not payload:
        return None
    
    user_id = payload.get("id")
    if not user_id:
        return None
        
    user = db.query(User).filter(User.id == user_id).first()
    return user

def require_auth(
    user: Optional[User] = Depends(get_current_user)
) -> User:
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in."
        )
    return user

def require_admin(
    user: User = Depends(require_auth)
) -> User:
    if user.role not in ["admin", "agent"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin credentials required."
        )
    return user

def require_strict_admin(
    user: User = Depends(require_auth)
) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Strict admin role required for direct financial actions."
        )
    return user
