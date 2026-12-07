"""Persistence helpers for opportunities and inbound alert emails."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import InboundEmail, Opportunity

MAX_EMAIL_ATTEMPTS = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OpportunityRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, opportunity_id: int) -> Opportunity | None:
        return self.session.get(Opportunity, opportunity_id)

    def get_by_url(self, url: str) -> Opportunity | None:
        return self.session.scalar(select(Opportunity).where(Opportunity.url == url))

    def add(self, opportunity: Opportunity) -> Opportunity | None:
        """Insert a new row. Return None when the URL already exists."""
        self.session.add(opportunity)
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            return None
        self.session.refresh(opportunity)
        return opportunity

    def list_page(self, offset: int, limit: int) -> tuple[list[Opportunity], int]:
        total = self.session.scalar(select(func.count()).select_from(Opportunity)) or 0
        rows = list(
            self.session.scalars(
                select(Opportunity)
                .order_by(Opportunity.discovered_at.desc(), Opportunity.id.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        return rows, int(total)

    def pending_notifications(self) -> list[Opportunity]:
        return list(
            self.session.scalars(
                select(Opportunity)
                .where(Opportunity.notification_sent.is_(False))
                .order_by(Opportunity.discovered_at.asc(), Opportunity.id.asc())
            )
        )

    def mark_notified(self, opportunity: Opportunity, sent_at: datetime | None = None) -> None:
        opportunity.notification_sent = True
        opportunity.notification_sent_at = sent_at or utcnow()
        self.session.commit()


class EmailRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, subject: str, body: str, received_at: datetime | None) -> InboundEmail:
        row = InboundEmail(
            subject=subject or "",
            body=body,
            received_at=received_at,
            processed=False,
            attempts=0,
            created_at=utcnow(),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def pending(self) -> list[InboundEmail]:
        return list(
            self.session.scalars(
                select(InboundEmail)
                .where(
                    InboundEmail.processed.is_(False),
                    InboundEmail.attempts < MAX_EMAIL_ATTEMPTS,
                )
                .order_by(InboundEmail.id.asc())
            )
        )

    def mark_processed(self, email: InboundEmail) -> None:
        email.processed = True
        email.processed_at = utcnow()
        email.last_error = None
        self.session.commit()

    def mark_failed(self, email: InboundEmail, error: str) -> None:
        email.attempts += 1
        email.last_error = error[:2000]
        if email.attempts >= MAX_EMAIL_ATTEMPTS:
            email.processed = True
            email.processed_at = utcnow()
        self.session.commit()
