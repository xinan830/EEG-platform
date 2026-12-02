"""Application-owned bounded JSON checkpoints; every seek uses ascending canonical frames."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError


State = TypeVar("State", bound=BaseModel)
Result = TypeVar("Result")
_LOCKS = tuple(RLock() for _ in range(32))
_PRUNE_LOCK = RLock()
MAX_CHECKPOINT_BYTES = 65536
MAX_CHECKPOINT_FILES = 1024


def canonical_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


class ReplayCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: str = "stateful-replay-checkpoint-v1"
    identity_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    frame_index: int = Field(ge=0)
    state: dict[str, JsonValue]
    state_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class StatefulReplayStore:
    """No pickle or in-memory history survives cache clear; disk is disposable and bounded."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def replay(self, identity: dict, target_index: int, seed: State,
               advance: Callable[[State, int], Result], *, check_cancelled: Callable[[], None],
               validate_checkpoint: Callable[[State, int], bool], restore: bool = True) -> tuple[Result, State]:
        if type(target_index) is not int or target_index < 0:
            raise ValueError("REPLAY_TARGET_INVALID")
        key = canonical_digest(identity)
        check_cancelled()
        index, state = self._restore(key, target_index, seed, validate_checkpoint) if restore else (-1, seed.model_copy(deep=True))
        staged = deque(maxlen=128)
        for frame_index in range(index + 1, target_index + 1):
            check_cancelled()
            result = advance(state, frame_index)
            check_cancelled()
            if (frame_index + 1) % 30 == 0:
                staged.append((frame_index, state.model_dump(mode="json")))
        check_cancelled()
        with _LOCKS[int(key[:8], 16) % len(_LOCKS)]:
            self._publish(key, staged, check_cancelled)
        return result, state

    def _restore(self, key, target, seed, validate):
        candidates = sorted(self.directory.glob(f"replay-{key}-*.json"), reverse=True)
        for path in candidates:
            try:
                index = int(path.stem.rsplit("-", 1)[1])
                if index >= target:
                    continue
                if path.stat().st_size > MAX_CHECKPOINT_BYTES:
                    continue
                checkpoint = ReplayCheckpoint.model_validate_json(path.read_bytes())
                if (checkpoint.schema_version != "stateful-replay-checkpoint-v1"
                        or checkpoint.identity_sha256 != key or checkpoint.frame_index != index
                        or canonical_digest(checkpoint.state) != checkpoint.state_sha256):
                    continue
                state = type(seed).model_validate(checkpoint.state)
                if validate(state, index):
                    return index, state
            except (OSError, ValueError, ValidationError):
                continue
        return -1, seed.model_copy(deep=True)

    def _publish(self, key, staged, check_cancelled):
        if not staged:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        written = []
        try:
            for index, state in staged:
                check_cancelled()
                target = self.directory / f"replay-{key}-{index:012d}.json"
                checkpoint = ReplayCheckpoint(identity_sha256=key, frame_index=index, state=state,
                                              state_sha256=canonical_digest(state))
                raw = checkpoint.model_dump_json().encode()
                if len(raw) > MAX_CHECKPOINT_BYTES:
                    raise ValueError("REPLAY_STATE_TOO_LARGE")
                try:
                    if target.read_bytes() == raw:
                        continue
                except FileNotFoundError:
                    pass
                temporary = target.with_name(f"{target.stem}-{uuid4().hex}.json")
                try:
                    temporary.write_bytes(raw)
                    check_cancelled()
                    os.replace(temporary, target)
                    written.append(target)
                finally:
                    temporary.unlink(missing_ok=True)
            check_cancelled()
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        with _PRUNE_LOCK:
            files = []
            for path in self.directory.glob("replay-*.json"):
                try:
                    files.append((path.stat().st_mtime_ns, path))
                except FileNotFoundError:
                    continue
            for _, path in sorted(files)[:-MAX_CHECKPOINT_FILES]:
                path.unlink(missing_ok=True)
