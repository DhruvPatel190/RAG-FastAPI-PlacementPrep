from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from backend.config.db import get_db
from backend.config.models import User, Resume
from backend.routes.auth import get_current_user
from backend.services.ai_service import run_resume_coach_chat
from backend.services.ai_service import generate_resume_summary
from backend.config.models import ChatConversation, ChatMessage

router = APIRouter(prefix="/chat", tags=["Chat"])

class ChatMessageSchema(BaseModel):
    role: str
    content: str

class ResumeCoachRequest(BaseModel):
    query: str = ""
    resumeId: Optional[str] = None
    resumeText: Optional[str] = None
    messages: Optional[List[ChatMessageSchema]] = None
    conversationId: Optional[int] = None
    startNewConversation: Optional[bool] = False

@router.post("/resume-coach")
def resume_coach(body: ResumeCoachRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resume_text = body.resumeText or ""
    resume_id = None

    if body.resumeId:
        try:
            resume_id = int(body.resumeId)
            resume = db.query(Resume).filter(Resume.id == resume_id, Resume.user_id == current_user.id).first()
            if not resume:
                raise HTTPException(status_code=404, detail="Resume not found")
            resume_text = resume.raw_text
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid resume ID")

    if not resume_text:
        active_resume = db.query(Resume).filter(Resume.user_id == current_user.id, Resume.is_active == True).first()
        if active_resume:
            resume_text = active_resume.raw_text
            resume_id = active_resume.id

    messages = [msg.dict() for msg in (body.messages or []) if msg.content and msg.role]
    query_text = (body.query or "").strip()

    def query_requires_resume(query: str) -> bool:
        terms = [
            'resume', 'cv', 'career', 'skills', 'experience', 'job', 'application', 'interview',
            'portfolio', 'background', 'work history', 'strong points', 'weaknesses', 'strengths',
            'skills to learn', 'cover letter', 'hiring', 'recruiter', 'job search'
        ]
        q = query.lower()
        return any(term in q for term in terms)

    if query_requires_resume(query_text) and (not resume_text or len(resume_text.strip()) < 50):
        raise HTTPException(status_code=400, detail="Resume text is required for resume coaching questions")

    try:
        response = run_resume_coach_chat(resume_text=resume_text or "", messages=messages, query=query_text)
        summary = generate_resume_summary(resume_text) if resume_text and len(resume_text.strip()) >= 50 else {}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Resume coach failed: {str(e)}")

    # Persist conversation as ChatConversation + ChatMessage rows
    conv = None
    # If conversationId provided, load that conversation directly
    if getattr(body, 'conversationId', None):
        conv = db.query(ChatConversation).filter(ChatConversation.id == int(body.conversationId), ChatConversation.user_id == current_user.id).first()
    # If user explicitly requested a new chat, do not reuse existing resume conversations
    if not conv and getattr(body, 'startNewConversation', False):
        conv = None
    # Otherwise reuse the latest resume conversation for this resume if available
    if not conv and hasattr(body, 'resumeId') and body.resumeId:
        try:
            conv = db.query(ChatConversation).filter(
                ChatConversation.user_id == current_user.id,
                ChatConversation.resume_id == int(body.resumeId)
            ).order_by(ChatConversation.updated_at.desc()).first()
        except Exception:
            conv = None

    if not conv:
        conv = ChatConversation(user_id=current_user.id, resume_id=resume_id)
        db.add(conv)
        db.commit()
        db.refresh(conv)

    # Persist only the current user query and assistant response to avoid duplicating history
    if body.query and body.query.strip():
        user_row = ChatMessage(conversation_id=conv.id, role='user', content=body.query.strip())
        db.add(user_row)

    assistant_row = ChatMessage(conversation_id=conv.id, role='assistant', content=response)
    db.add(assistant_row)
    # Also update legacy JSON column for compatibility
    all_msgs = []
    for msg in db.query(ChatMessage).filter(ChatMessage.conversation_id == conv.id).order_by(ChatMessage.ts.asc()).all():
        all_msgs.append({"role": msg.role, "content": msg.content, "ts": msg.ts.isoformat()})
    conv.messages = all_msgs
    db.commit()
    conv_id = conv.id

    return {
        "success": True,
        "resumeId": str(resume_id) if resume_id else None,
        "conversationId": str(conv_id),
        "response": response.strip(),
        "summary": summary
    }


@router.get("/conversations")
def list_conversations(resumeId: Optional[int] = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(ChatConversation).filter(ChatConversation.user_id == current_user.id)
    if resumeId:
        q = q.filter(ChatConversation.resume_id == int(resumeId))
    convs = q.order_by(ChatConversation.updated_at.desc()).all()
    out = []
    for c in convs:
        last_msg = None
        last = db.query(ChatMessage).filter(ChatMessage.conversation_id == c.id).order_by(ChatMessage.ts.desc()).first()
        if last:
            last_msg = {"role": last.role, "content": last.content, "ts": last.ts.isoformat()}
        out.append({"id": c.id, "resume_id": c.resume_id, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat(), "last_message": last_msg})
    return {"success": True, "conversations": out}


@router.get("/conversation/{conv_id}")
def get_conversation(conv_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conv_id, ChatConversation.user_id == current_user.id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = db.query(ChatMessage).filter(ChatMessage.conversation_id == conv.id).order_by(ChatMessage.ts.asc()).all()
    out_msgs = [{"role": m.role, "content": m.content, "ts": m.ts.isoformat()} for m in msgs]
    return {"success": True, "conversation": {"id": conv.id, "resume_id": conv.resume_id, "messages": out_msgs, "created_at": conv.created_at.isoformat(), "updated_at": conv.updated_at.isoformat()}}


@router.post("/conversation/{conv_id}/regenerate-summary")
def regenerate_summary(conv_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conv_id, ChatConversation.user_id == current_user.id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    resume_text = ""
    if conv.resume_id:
        resume = db.query(Resume).filter(Resume.id == conv.resume_id).first()
        if resume:
            resume_text = resume.raw_text
    if not resume_text:
        raise HTTPException(status_code=400, detail="No resume available for this conversation to summarize")
    try:
        summary = generate_resume_summary(resume_text)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Summary generation failed: {str(e)}")
    return {"success": True, "summary": summary}
