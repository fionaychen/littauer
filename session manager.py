# session_manager.py

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class SessionContext:
    user_id: str
    org_id: str
    access_token: str
    refresh_token: Optional[str] = None
    expires_at: Optional[int] = None


class SessionManager:
    def __init__(self, auth_client, session_store):
        self.auth_client = auth_client
        self.session_store = session_store

    def switch_organization(self, user_id: str, target_org_id: str) -> SessionContext:
        """
        Preserve the active session when the user switches organizations.

        The previous implementation invalidated the session context during
        org switch, which caused unnecessary sign-outs for users with multiple
        organizations.
        """
        current_session = self.session_store.get_active_session(user_id)
        if current_session is None:
            raise ValueError(f"No active session found for user {user_id}")

        if current_session.org_id == target_org_id:
            logger.info("User %s already active in org %s", user_id, target_org_id)
            return current_session

        logger.info(
            "Switching user %s from org %s to org %s",
            user_id,
            current_session.org_id,
            target_org_id,
        )

        # Refresh token before changing org context to avoid dropping auth state.
        refreshed_tokens = self.auth_client.refresh_session(
            access_token=current_session.access_token,
            refresh_token=current_session.refresh_token,
            org_id=target_org_id,
        )

        updated_session = SessionContext(
            user_id=user_id,
            org_id=target_org_id,
            access_token=refreshed_tokens["access_token"],
            refresh_token=refreshed_tokens.get("refresh_token", current_session.refresh_token),
            expires_at=refreshed_tokens.get("expires_at"),
        )

        self.session_store.save_active_session(user_id, updated_session)
        self._update_org_context_cookie(user_id, target_org_id)

        return updated_session

    def _update_org_context_cookie(self, user_id: str, org_id: str) -> None:
        """
        Update the org context cookie without clearing the browser session.
        """
        logger.debug("Updating org context cookie for user %s -> %s", user_id, org_id)
        self.session_store.set_cookie(
            key="active_org",
            value=org_id,
            http_only=True,
            secure=True,
            same_site="Lax",
        )


def handle_org_switch(request, session_manager: SessionManager):
    user_id = request.user.id
    target_org_id = request.json["org_id"]

    try:
        session = session_manager.switch_organization(user_id, target_org_id)
        return {
            "status": "ok",
            "user_id": session.user_id,
            "org_id": session.org_id,
        }
    except Exception as exc:
        logger.exception("Failed to switch organization for user %s", user_id)
        return {"status": "error", "message": str(exc)}, 500