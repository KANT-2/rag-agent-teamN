"""All user-facing 'today' counters use the Korean calendar day."""
from datetime import timezone
from zoneinfo import ZoneInfo
from app.schemas.models import utcnow
SEOUL=ZoneInfo('Asia/Seoul')
def today_start(now=None):
    return (now or utcnow()).astimezone(SEOUL).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
