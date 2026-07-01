import secrets
from datetime import datetime, timedelta
from fastapi import APIRouter, Request, Response, HTTPException, Depends
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from backend.config.db import get_db
from backend.config.models import User
from backend.services.token_service import (
    hash_password, verify_password, sign_access_token, sign_refresh_token,
    verify_access_token, verify_refresh_token, get_cookie_options
)
from backend.services.email_service import send_verification_email, send_password_reset_email
from backend.config.utils import get_frontend_url

router = APIRouter(prefix="/auth", tags=["Auth"])

# Schemas
class RegisterSchema(BaseModel):
    name: str
    email: str
    password: str

class LoginSchema(BaseModel):
    email: str
    password: str

class ForgotPasswordSchema(BaseModel):
    email: str

class ResetPasswordSchema(BaseModel):
    token: str
    password: str

# Helper to serialize user
def serialize_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "avatar": user.avatar,
        "isVerified": user.is_verified,
        "totalInterviews": user.total_interviews,
        "avgScore": user.avg_score,
        "createdAt": user.created_at.isoformat() if user.created_at else ""
    }

# Dependency for route protection
def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = None
    auth_header = request.headers.get("Authorization")
    
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
    else:
        token = request.cookies.get("accessToken")

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        decoded = verify_access_token(token)
    except Exception as e:
        raise HTTPException(status_code=401, detail=str(e))

    user = db.query(User).filter(User.id == int(decoded["id"])).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user

@router.post("/register")
def register(body: RegisterSchema, request: Request, response: Response, db: Session = Depends(get_db)):
    email_lower = body.email.strip().lower()
    
    if not body.name or not body.email or not body.password:
        raise HTTPException(status_code=400, detail="All fields are required")
        
    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
        
    existing = db.query(User).filter(User.email == email_lower).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    hashed = hash_password(body.password)
    verification_token = secrets.token_hex(32)
    
    new_user = User(
        name=body.name.strip(),
        email=email_lower,
        password=hashed,
        avatar="",
        is_verified=False,
        verification_token=verification_token,
        total_interviews=0,
        avg_score=0.0
    )
    
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    
    user_id = str(new_user.id)

    # Send verification email
    try:
        frontend_url = get_frontend_url(request)
        send_verification_email(email_lower, body.name, verification_token, frontend_url=frontend_url)
    except Exception as e:
        print(f"Failed to send email: {e}")

    access_token = sign_access_token(user_id)
    refresh_token = sign_refresh_token(user_id)
    
    new_user.refresh_token = refresh_token
    db.commit()

    # Set cookies
    access_cookie = get_cookie_options(7)
    refresh_cookie = get_cookie_options(30)
    
    response.set_cookie(key="accessToken", value=access_token, **access_cookie)
    response.set_cookie(key="refreshToken", value=refresh_token, **refresh_cookie)
    
    return {
        "success": True,
        "user": serialize_user(new_user),
        "accessToken": access_token
    }

@router.post("/login")
def login(body: LoginSchema, response: Response, db: Session = Depends(get_db)):
    email_lower = body.email.strip().lower()

    if not body.email or not body.password:
        raise HTTPException(status_code=400, detail="Email and password required")

    user = db.query(User).filter(User.email == email_lower).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not verify_password(body.password, user.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    user_id = str(user.id)
    access_token = sign_access_token(user_id)
    refresh_token = sign_refresh_token(user_id)

    user.refresh_token = refresh_token
    db.commit()

    access_cookie = get_cookie_options(7)
    refresh_cookie = get_cookie_options(30)

    response.set_cookie(key="accessToken", value=access_token, **access_cookie)
    response.set_cookie(key="refreshToken", value=refresh_token, **refresh_cookie)

    return {
        "success": True,
        "user": serialize_user(user),
        "accessToken": access_token
    }

@router.post("/logout")
def logout(response: Response, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.refresh_token = None
    db.commit()
    
    response.delete_cookie(key="accessToken")
    response.delete_cookie(key="refreshToken")
    
    return {"success": True, "message": "Logged out"}

@router.post("/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get("refreshToken")
    if not token:
        raise HTTPException(status_code=401, detail="No refresh token")

    try:
        decoded = verify_refresh_token(token)
    except Exception as e:
        raise HTTPException(status_code=401, detail=str(e))

    user = db.query(User).filter(User.id == int(decoded["id"])).first()
    if not user or user.refresh_token != token:
        raise HTTPException(status_code=401, detail="Token invalid or expired")

    user_id = str(user.id)
    access_token = sign_access_token(user_id)
    
    access_cookie = get_cookie_options(7)
    response.set_cookie(key="accessToken", value=access_token, **access_cookie)

    return {
        "success": True,
        "accessToken": access_token
    }

@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return {
        "success": True,
        "user": serialize_user(current_user)
    }

@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordSchema, request: Request, db: Session = Depends(get_db)):
    email_lower = body.email.strip().lower()
    
    user = db.query(User).filter(User.email == email_lower).first()
    if not user:
        # Avoid user enumeration
        return {"success": True, "message": "Password reset link sent if email exists"}

    reset_token = secrets.token_hex(32)
    expires = datetime.utcnow() + timedelta(hours=1)
    
    user.reset_password_token = reset_token
    user.reset_password_expires = expires
    db.commit()

    try:
        frontend_url = get_frontend_url(request)
        send_password_reset_email(email_lower, user.name, reset_token, frontend_url=frontend_url)
    except Exception as e:
        print(f"Failed to send email: {e}")

    return {"success": True, "message": "Password reset link sent"}

@router.post("/reset-password")
def reset_password(body: ResetPasswordSchema, db: Session = Depends(get_db)):
    user = db.query(User).filter(
        User.reset_password_token == body.token,
        User.reset_password_expires > datetime.utcnow()
    ).first()
    
    if not user:
        raise HTTPException(status_code=400, detail="Token invalid or expired")

    if len(body.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    hashed = hash_password(body.password)
    
    user.password = hashed
    user.reset_password_token = None
    user.reset_password_expires = None
    db.commit()

    return {"success": True, "message": "Password reset successful"}

@router.get("/verify/{token}")
def verify_email(token: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.verification_token == token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Verification token is invalid")

    user.is_verified = True
    user.verification_token = None
    db.commit()

    return {"success": True, "message": "Account verified successfully"}
