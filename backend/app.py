import os
import secrets
from contextlib import asynccontextmanager
from hashlib import sha256
from time import time

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, create_engine, delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

COOKIE = "storefront_session"
SESSION_AGE = 60 * 60


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    google_id: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    picture: Mapped[str | None]
    created_at: Mapped[int]
    last_login: Mapped[int]


class CustomerSession(Base):
    __tablename__ = "customer_sessions"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    created_at: Mapped[int]
    expires_at: Mapped[int] = mapped_column(index=True)
    revoked_at: Mapped[int | None]


class Credential(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)


class CustomerProfile(BaseModel):
    name: str
    email: str
    picture: str | None


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def create_app(client_id: str, origin: str, database_url: str) -> FastAPI:
    engine = create_engine(database_url)
    secure_cookie = origin.startswith("https://")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    def get_db():
        with Session(engine) as db:
            yield db

    def require_store_origin(request: Request):
        if request.headers.get("origin") != origin:
            raise HTTPException(403, "Request must come from this storefront.")

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/auth/google", status_code=204, dependencies=[Depends(require_store_origin)])
    def google_login(body: Credential, request: Request, db: Session = Depends(get_db)):
        if not client_id:
            raise HTTPException(503, "Google sign-in is not configured.")
        try:
            claims = id_token.verify_oauth2_token(body.credential, GoogleRequest(), client_id)
        except TransportError as exc:
            raise HTTPException(503, "Google sign-in is temporarily unavailable.") from exc
        except (ValueError, GoogleAuthError) as exc:
            raise HTTPException(401, "Google credential is invalid or expired.") from exc

        google_id, email = claims.get("sub"), claims.get("email")
        if not google_id or not email or claims.get("email_verified") is not True:
            raise HTTPException(401, "A Google account with a verified email is required.")

        now = int(time())
        profile = {
            "email": email,
            "name": claims.get("name") or email,
            "picture": claims.get("picture"),
            "last_login": now,
        }
        upsert = insert(Customer).values(google_id=google_id, created_at=now, **profile)
        upsert = upsert.on_conflict_do_update(
            index_elements=[Customer.google_id], set_=profile
        ).returning(Customer.id)

        token = secrets.token_urlsafe(32)
        try:
            customer_id = db.execute(upsert).scalar_one()
            db.execute(delete(CustomerSession).where(CustomerSession.expires_at <= now))
            previous_token = request.cookies.get(COOKIE)
            if previous_token:
                db.execute(update(CustomerSession).where(
                    CustomerSession.token_hash == token_hash(previous_token)
                ).where(CustomerSession.revoked_at.is_(None)).values(revoked_at=now))
            db.add(CustomerSession(
                token_hash=token_hash(token),
                customer_id=customer_id,
                created_at=now,
                expires_at=now + SESSION_AGE,
            ))
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409, "This email is already linked to another store account.") from exc

        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            COOKIE, token, max_age=SESSION_AGE, httponly=True, secure=secure_cookie, samesite="lax"
        )
        return response

    @app.get("/api/auth/me", response_model=CustomerProfile)
    def current_customer(request: Request, response: Response, db: Session = Depends(get_db)):
        token = request.cookies.get(COOKIE)
        customer = None
        if token:
            customer = db.scalar(
                select(Customer)
                .join(CustomerSession)
                .where(CustomerSession.token_hash == token_hash(token))
                .where(CustomerSession.expires_at > int(time()))
                .where(CustomerSession.revoked_at.is_(None))
            )
        if customer is None:
            raise HTTPException(401, "Sign in to view your store account.", headers={"Cache-Control": "no-store"})
        response.headers["Cache-Control"] = "no-store"
        return customer

    @app.post("/api/auth/logout", status_code=204, dependencies=[Depends(require_store_origin)])
    def logout(request: Request, db: Session = Depends(get_db)):
        token = request.cookies.get(COOKIE)
        revoked = False
        if token:
            now = int(time())
            result = db.execute(
                update(CustomerSession)
                .where(CustomerSession.token_hash == token_hash(token))
                .where(CustomerSession.expires_at > now)
                .where(CustomerSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            db.commit()
            revoked = result.rowcount == 1
        response = Response(status_code=204 if revoked else 401, headers={"Cache-Control": "no-store"})
        response.delete_cookie(COOKIE, secure=secure_cookie, httponly=True, samesite="lax")
        return response

    return app


app = create_app(
    client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
    origin=os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"),
    database_url=os.getenv("DATABASE_URL", "sqlite:///./auth_poc.db"),
)
