"""Calendar-related HTTP routes (implemented in a later ticket)."""
from fastapi import APIRouter
router = APIRouter(prefix="/api/calendar", tags=["calendar"])
