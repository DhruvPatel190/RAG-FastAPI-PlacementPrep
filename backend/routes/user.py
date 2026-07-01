from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from backend.config.db import get_db
from backend.config.models import User, Report
from backend.routes.auth import get_current_user, serialize_user
from backend.services.token_service import hash_password, verify_password

router = APIRouter(prefix="/user", tags=["User"])

class UpdateProfileSchema(BaseModel):
    name: str = None
    avatar: str = None

class ChangePasswordSchema(BaseModel):
    currentPassword: str
    newPassword: str

@router.get("/profile")
def get_profile(current_user: User = Depends(get_current_user)):
    return {"success": True, "user": serialize_user(current_user)}

@router.put("/profile")
def update_profile(body: UpdateProfileSchema, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.name is not None:
        current_user.name = body.name
    if body.avatar is not None:
        current_user.avatar = body.avatar
        
    db.commit()
    db.refresh(current_user)

    return {"success": True, "user": serialize_user(current_user)}

@router.put("/password")
def change_password(body: ChangePasswordSchema, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.currentPassword, current_user.password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
        
    if len(body.newPassword) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters")
        
    hashed = hash_password(body.newPassword)
    current_user.password = hashed
    db.commit()
    
    return {"success": True, "message": "Password updated"}

@router.get("/stats")
def get_stats(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from backend.config.models import Interview
    
    total = db.query(Interview).filter(Interview.user_id == current_user.id).count()
    completed = db.query(Interview).filter(
        Interview.user_id == current_user.id,
        Interview.status == "completed"
    ).count()
    
    reports = db.query(Report).filter(Report.user_id == current_user.id).order_by(Report.created_at.desc()).all()
    
    avg_score = 0.0
    best = 0.0
    trend = []
    
    if reports:
        overall_scores = [r.scores.get("overall", 0) for r in reports]
        avg_score = round(sum(overall_scores) / len(overall_scores), 1)
        best = max(overall_scores)
        
        # Get recent 5, reverse to chronological
        recent_5 = reports[:5]
        recent_5.reverse()
        
        trend = [
            {
                "score": r.scores.get("overall", 0),
                "date": r.created_at.isoformat() if r.created_at else ""
            }
            for r in recent_5
        ]
        
    return {
        "success": True,
        "stats": {
            "total": total,
            "completed": completed,
            "avgScore": avg_score,
            "best": best,
            "trend": trend
        }
    }
