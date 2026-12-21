"""One bounded PTZ target per active Smart Life preview. No capture or motor loop."""

from dataclasses import dataclass, field
from secrets import token_urlsafe
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Direction = Literal["left", "right", "up", "down"]
Token = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{20,64}$")]
Offset = Annotated[float, Field(ge=-1, le=1)]
STEP_INTERVAL = 1.2
SETTLE_SECONDS = 0.6
MIN_SCORE = 0.60
MAX_WEAK_SECONDS = 1.0
MAX_GAP = 2.0
MAX_STEPS = 20
CENTER = 0.25


class FollowStop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop: Token


class FollowSample(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    token: Token | None = None
    source_id: Literal["xiaomi"]
    origin: Literal["upload"]
    profile: Literal["hog", "segformer"]
    session_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    track_id: int = Field(strict=True, gt=0)
    sequence: int = Field(strict=True, gt=0)
    captured_ms: float = Field(ge=0)
    center_offset: tuple[Offset, Offset]
    label: str | None = Field(default=None, min_length=1, max_length=128)
    score: float | None = Field(default=None, ge=0, le=1)

    def reliable(self) -> bool:
        # Legacy clients send neither field. Never downgrade a labelled session.
        return (self.score is None and self.label is None) or (
            self.score is not None and self.score >= MIN_SCORE
        )

    def direction(self) -> Direction | None:
        x, y = self.center_offset
        if max(abs(x), abs(y)) <= CENTER:
            return None
        if abs(x) > abs(y):
            return "right" if x > 0 else "left"
        return "down" if y > 0 else "up"


@dataclass
class Follow:
    last: FollowSample
    updated: float
    serial: int
    token: str = field(default_factory=lambda: token_urlsafe(24))
    steps: int = 0
    moved: float = float("-inf")

    pending: Direction | None = field(init=False)
    reliable_at: float = field(init=False)
    state: str = field(init=False)

    def __post_init__(self):
        if not self.last.reliable():
            raise ValueError("Uncertain PTZ target")
        self.reliable_at = self.updated
        self.pending = self.last.direction()
        self.state = "confirming" if self.pending else "centered"

    def response(self, direction: Direction | None) -> dict[str, str | int | None]:
        return {
            "token": self.token,
            "direction": direction,
            "state": self.state,
            "steps": self.steps,
            "limit": MAX_STEPS,
        }

    def update(self, sample: FollowSample, now: float, serial: int) -> Direction | None:
        previous = self.last
        if (
            now - self.updated >= MAX_GAP
            or sample.label != previous.label
            or (sample.score is None) != (previous.score is None)
            or sample.track_id != previous.track_id
            or sample.session_id != previous.session_id
            or sample.profile != previous.profile
            or sample.sequence <= previous.sequence
            or not 0 < sample.captured_ms - previous.captured_ms < MAX_GAP * 1000
            or self.steps >= MAX_STEPS
        ):
            raise ValueError("PTZ target expired")
        self.last = sample
        if serial <= self.serial:
            # One JPEG may count at most once, even if a client resubmits it.
            return None
        self.updated = now
        self.serial = serial
        if not sample.reliable():
            if now - self.reliable_at >= MAX_WEAK_SECONDS:
                raise ValueError("Uncertain PTZ target")
            self.pending = None
            self.state = "uncertain"
            return None
        self.reliable_at = now
        elapsed = now - self.moved
        if elapsed < SETTLE_SECONDS:
            self.pending = None
            self.state = "settling"
            return None
        direction = sample.direction()
        confirmed = direction == self.pending
        self.pending = direction
        if not direction:
            self.state = "centered"
            return None
        if not confirmed or elapsed < STEP_INTERVAL:
            self.state = "confirming" if elapsed >= STEP_INTERVAL else "settling"
            return None
        self.steps += 1
        self.moved = now
        self.pending = None
        self.state = "limit" if self.steps == MAX_STEPS else "settling"
        return direction
