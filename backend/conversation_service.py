"""Private conversation history routes and persistence."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from usage_service import require_metered_user
from models import Conversation, ChatTurn, get_db
from schemas import AskResponse, ConversationOut, ConversationDetail, ChatTurnOut

router = APIRouter(prefix="/conversations", tags=["Conversations"])


def get_owned_conversation(
    db: Session, conversation_id: int, user_sub: str, lock: bool = False
) -> Conversation:
    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.owner_sub == user_sub,
    )
    if lock:
        statement = statement.with_for_update()
    conversation = db.execute(statement).scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


def save_chat_turn(
    db: Session,
    user_sub: str,
    question: str,
    answer: AskResponse,
    conversation_id: int | None = None,
) -> AskResponse:
    try:
        if conversation_id is None:
            conversation = Conversation(owner_sub=user_sub, title=question.strip()[:120])
            db.add(conversation)
            db.flush()
        else:
            conversation = get_owned_conversation(
                db, conversation_id, user_sub, lock=True
            )

        saved_response = answer.model_dump(
            mode="json", exclude={"conversation_id", "turn_id"}
        )
        turn = ChatTurn(
            conversation_id=conversation.id, question=question, response=saved_response
        )
        conversation.updated_at = datetime.now(timezone.utc)
        db.add(turn)
        db.flush()
        result = answer.model_copy(update={
            "conversation_id": conversation.id, "turn_id": turn.id
        })
        db.commit()
        return result
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to save conversation.") from None


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    db: Session = Depends(get_db), user_sub: str = Depends(require_metered_user)
):
    return db.execute(
        select(Conversation)
        .where(Conversation.owner_sub == user_sub)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(100)
    ).scalars().all()


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_metered_user),
):
    conversation = get_owned_conversation(db, conversation_id, user_sub)
    turns = db.execute(
        select(ChatTurn)
        .where(ChatTurn.conversation_id == conversation.id)
        .order_by(ChatTurn.id.asc())
    ).scalars().all()
    # For consistency, response identifiers match the loaded turn.
    saved_turns = []
    for turn in turns:
        saved = ChatTurnOut.model_validate(turn)
        saved.response = saved.response.model_copy(update={
            "conversation_id": conversation.id, "turn_id": turn.id
        })
        saved_turns.append(saved)
    return ConversationDetail(
        id=conversation.id,
        title=conversation.title,
        updated_at=conversation.updated_at,
        turns=saved_turns,
    )


@router.delete("/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_metered_user),
):
    conversation = get_owned_conversation(db, conversation_id, user_sub, lock=True)
    try:
        db.delete(conversation)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=500, detail="Unable to delete conversation.") from None
    return {"status": "deleted", "id": conversation_id}
