"""Candidate Profile, Preferences, Resume, and GDPR Purge Application Service."""
from typing import Any, Dict, Optional

from infrastructure.persistence.cache_store import get_user_lock
from infrastructure.persistence.candidate_repository import CandidateRepository
from infrastructure.persistence.supabase_client import SupabaseClientManager, supabase_client_manager


class ProfileService:
    """Coordinates mutex-serialized profile, preferences, resume, and account deletion operations."""

    def __init__(
        self,
        candidate_repo: Optional[CandidateRepository] = None,
        client_manager: Optional[SupabaseClientManager] = None,
    ) -> None:
        self._client_manager = client_manager or supabase_client_manager
        self.candidate_repo = candidate_repo or CandidateRepository(client_manager=self._client_manager)

    async def get_profile(self, uid: str) -> Optional[Dict[str, Any]]:
        return await self.candidate_repo.load_user_profile(uid)

    async def save_profile(self, uid: str, profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        async with get_user_lock(uid):
            return await self.candidate_repo.save_user_profile(uid, profile)

    async def get_preferences(self, uid: str) -> Optional[Dict[str, Any]]:
        return await self.candidate_repo.load_user_preferences(uid)

    async def save_preferences(self, uid: str, prefs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        async with get_user_lock(uid):
            return await self.candidate_repo.save_user_preferences(uid, prefs)

    async def get_resume(self, uid: str) -> Optional[Dict[str, Any]]:
        return await self.candidate_repo.load_user_resume(uid)

    async def save_resume(self, uid: str, resume_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        async with get_user_lock(uid):
            return await self.candidate_repo.save_user_resume(uid, resume_data)

    async def delete_account(self, uid: str) -> tuple[bool, bool]:
        """Returns (purged_ok, db_connected)."""
        async with get_user_lock(uid):
            ok = await self.candidate_repo.purge_user_account(uid)
            return ok, self._client_manager.is_connected()
