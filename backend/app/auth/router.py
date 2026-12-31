from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from passlib.context import CryptContext
from app.database import get_db
from app.models import User, Subscription
from app.schemas import UserRegister, UserLogin, TokenWithUser, UserOut
from app.auth.jwt import create_access_token
from app.auth.dependencies import get_current_user
from app.config import settings
from app.notifications import notify_new_user
import uuid
import hashlib
import time
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

# Slow down password guessing: MAX_FAILS wrong passwords for one email locks it
# for LOCK_SECONDS. In memory is enough for the single web worker.
MAX_FAILS = 10
LOCK_SECONDS = 15 * 60
_fails: dict = {}


def _recent_fails(email: str) -> list:
    cutoff = time.monotonic() - LOCK_SECONDS
    recent = [t for t in _fails.get(email, []) if t > cutoff]
    if recent:
        _fails[email] = recent
    else:
        _fails.pop(email, None)
    return recent
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)


def _prepare_password(password: str) -> str:
    """
    SHA-256 pre-hash the password before bcrypt.
    bcrypt has a hard 72-byte limit — pre-hashing produces a fixed-length
    64-character hex string so any password length works safely.
    """
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return pwd_context.hash(_prepare_password(password))


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(_prepare_password(plain), hashed)


@router.post("/register", response_model=TokenWithUser)
def register(data: UserRegister, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    if len(data.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    try:
        if db.query(User).filter(User.email == data.email).first():
            raise HTTPException(status_code=400, detail="Email already registered")
        user = User(
            id=str(uuid.uuid4()),
            email=data.email,
            hashed_password=hash_password(data.password),
            trial_ends_at=datetime.utcnow() + timedelta(days=settings.TRIAL_DAYS),
            first_name=data.first_name,
            last_name=data.last_name,
            state=data.state,
            favorite_sport=data.favorite_sport,
            favorite_teams=data.favorite_teams,
            last_login_at=datetime.utcnow(),
            last_seen_at=datetime.utcnow(),
        )
        db.add(user)
        sub = Subscription(id=str(uuid.uuid4()), user_id=user.id, status="trialing")
        db.add(sub)
        db.commit()
        db.refresh(user)
        # Scheduled as a BackgroundTask (runs after the response is sent) and
        # handed a plain dict, not the live `user` row -- see
        # notifications.notify_new_user for why. A slow or misconfigured
        # SMTP server must never delay or break the new user's signup.
        background_tasks.add_task(notify_new_user, {
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "state": user.state,
            "favorite_sport": user.favorite_sport,
            "created_at": user.created_at,
            "trial_ends_at": user.trial_ends_at,
        })
        token = create_access_token({"sub": user.id})
        return TokenWithUser(access_token=token, user=UserOut.model_validate(user))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Registration failed for %s: %s", data.email, e)
        raise HTTPException(status_code=500, detail="Registration failed. Please try again.")


@router.post("/login", response_model=TokenWithUser)
def login(data: UserLogin, db: Session = Depends(get_db)):
    key = data.email.lower()
    if len(_recent_fails(key)) >= MAX_FAILS:
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in 15 minutes.")
    try:
        user = db.query(User).filter(User.email == data.email).first()
        if not user or not verify_password(data.password, user.hashed_password):
            _fails.setdefault(key, []).append(time.monotonic())
            raise HTTPException(status_code=401, detail="Invalid credentials")
        _fails.pop(key, None)
        if user.is_active is False:
            raise HTTPException(status_code=401, detail="Account disabled")
        try:
            user.last_login_at = user.last_seen_at = datetime.utcnow()
            db.commit()
        except Exception:
            db.rollback()
            logger.warning("last_login_at update failed", exc_info=True)
        token = create_access_token({"sub": user.id})
        return TokenWithUser(access_token=token, user=UserOut.model_validate(user))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Login failed for %s: %s", data.email, e)
        raise HTTPException(status_code=500, detail="Login failed. Please try again.")

@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)
