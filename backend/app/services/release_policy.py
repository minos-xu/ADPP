"""Redis-backed admission and conservative model metering across processes."""

import hashlib
import hmac
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from time import monotonic, time
from uuid import UUID, uuid4

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.document_schemas import ModelUsage

logger = logging.getLogger(__name__)

# AgentOps pairs INCR with expiry in a Lua operation. These scripts reserve only
# admitted requests and check all relevant dimensions before mutating counters.
RATE = """
for n=1,#KEYS do
  if tonumber(redis.call('GET', KEYS[n]) or '0') >= tonumber(ARGV[n*2-1]) then
    return math.max(1, redis.call('TTL', KEYS[n]))
  end
end
for n=1,#KEYS do
  if redis.call('INCR', KEYS[n]) == 1 then redis.call('EXPIRE', KEYS[n], ARGV[n*2]) end
end
return 0
"""

AGENT_ACQUIRE = """
local clock = redis.call('TIME')
local now = tonumber(clock[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('EXISTS', KEYS[2]) == 1 or redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then
  return -2
end
"""
# The limit and lease are committed by one Redis script.
AGENT_ACQUIRE += """
for n=3,4 do
  if tonumber(ARGV[n*2-3]) > 0 and tonumber(redis.call('GET', KEYS[n]) or '0') >= tonumber(ARGV[n*2-3]) then
    return math.max(1, redis.call('TTL', KEYS[n]))
  end
end
for n=3,4 do
  if redis.call('INCR', KEYS[n]) == 1 then redis.call('EXPIRE', KEYS[n], ARGV[n*2-2]) end
end
redis.call('SET', KEYS[2], ARGV[2], 'EX', 100)
redis.call('ZADD', KEYS[1], now+100, ARGV[2])
redis.call('EXPIRE', KEYS[1], 110)
return 0
"""

AGENT_RELEASE = """
if redis.call('GET', KEYS[2]) == ARGV[1] then redis.call('DEL', KEYS[2]) end
return redis.call('ZREM', KEYS[1], ARGV[1])
"""

MODEL_RESERVE = """
if redis.call('EXISTS', KEYS[5]) == 1 then return 1 end
local held = tonumber(ARGV[1])
for n=1,4 do
  local increment = (n % 2 == 1) and 1 or held
  if tonumber(ARGV[n+1]) > 0 and tonumber(redis.call('GET', KEYS[n]) or '0') + increment > tonumber(ARGV[n+1]) then
    return 0
  end
end
for n=1,4 do
  local increment = (n % 2 == 1) and 1 or held
  redis.call('INCRBY', KEYS[n], increment)
  if tonumber(ARGV[6]) > 0 and redis.call('TTL', KEYS[n]) < 0 then
    redis.call('EXPIRE', KEYS[n], ARGV[6])
  end
end
redis.call('SET', KEYS[5], ARGV[1], 'EX', 172800)
redis.call('XADD', KEYS[6], 'MAXLEN', '~', '1024', '*',
  'reservation',ARGV[7], 'kind',ARGV[8], 'actor',ARGV[9], 'task',ARGV[10],
  'state','reserved','held_tokens',ARGV[1])
return 1
"""

MODEL_SETTLE = """
local held = tonumber(redis.call('GET', KEYS[3]) or '-1')
if held < 0 then return 0 end
redis.call('DEL', KEYS[3])
local used = tonumber(ARGV[1])
if used >= 0 then
  for n=1,2 do
    if redis.call('EXISTS', KEYS[n]) == 1 then
      redis.call('INCRBY', KEYS[n], used-held)
    end
  end
end
redis.call('XADD', KEYS[4], 'MAXLEN', '~', '1024', '*',
 'reservation',ARGV[2], 'state',ARGV[3], 'duration_ms',ARGV[4],
 'prompt_tokens',ARGV[5], 'completion_tokens',ARGV[6], 'total_tokens',ARGV[1])
return 1
"""


class PolicyDenied(RuntimeError):
    def __init__(
        self, code: str, status: int = 429, retry_after: int | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after


@lru_cache(maxsize=4)
def redis_client(url: str) -> Redis:
    return Redis.from_url(
        url, socket_connect_timeout=1, socket_timeout=1, retry_on_timeout=False
    )


def evaluate(script: str, keys: list[str], *args: int | str) -> int:
    try:
        return int(
            redis_client(settings.REDIS_URL).eval(script, len(keys), *keys, *args)
        )
    except (RedisError, ValueError, TypeError):
        raise PolicyDenied("guard_unavailable", 503) from None


def identity(value: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), value.encode(), hashlib.sha256
    ).hexdigest()[:32]


def _rate_key(action: str, actor: str, window: int) -> str:
    return f"{settings.GUARD_NAMESPACE}:rate:{action}:{identity(actor)}:{window}:{int(time()) // window}"


def check_rate(action: str, actor: str, *limits: tuple[int, int]) -> None:
    if not settings.RELEASE_GUARDS_ENABLED:
        return
    keys = [_rate_key(action, actor, window) for _, window in limits]
    delay = evaluate(RATE, keys, *(value for item in limits for value in item))
    if delay:
        raise PolicyDenied("rate_limit", retry_after=delay)


@dataclass(frozen=True)
class AgentLease:
    keys: list[str]
    token: str


def _quota(limit: int) -> int:
    """Zero skips cumulative caps while keeping Redis usage accounting."""
    import os
    return 0 if os.getenv("ADPP_UNLIMITED_MODEL_QUOTA") == "1" else limit


def acquire_agent(actor: UUID) -> AgentLease:
    namespace = settings.GUARD_NAMESPACE
    keys = [namespace + ":agent:active", f"{namespace}:agent:owner:{actor}"]
    lease = AgentLease(keys, uuid4().hex)
    delay = evaluate(
        AGENT_ACQUIRE,
        [
            *keys,
            _rate_key("agent", str(actor), 60),
            _rate_key("agent", str(actor), 86400),
        ],
        settings.AGENT_GLOBAL_CONCURRENT,
        lease.token,
        settings.AGENT_PER_MINUTE,
        60,
        _quota(settings.AGENT_PER_DAY),
        86400,
    )
    if delay:
        raise PolicyDenied(
            "agent_busy" if delay < 0 else "rate_limit", retry_after=abs(delay)
        )
    return lease


def release_agent(lease: AgentLease) -> None:
    try:
        evaluate(AGENT_RELEASE, lease.keys, lease.token)
    except PolicyDenied:
        logger.warning(
            "Redis agent lease release was unavailable. The lease expires automatically."
        )


@dataclass
class ModelReservation:
    token: str
    keys: list[str]
    started: float
    usage: ModelUsage | None = None

    def finish(self, state: str) -> None:
        usage = self.usage
        total = usage.total_tokens if usage else None
        try:
            evaluate(
                MODEL_SETTLE,
                self.keys,
                total if total is not None and total > 0 else -1,
                self.token,
                state,
                int((monotonic() - self.started) * 1000),
                usage.prompt_tokens
                if usage and usage.prompt_tokens is not None
                else -1,
                usage.completion_tokens
                if usage and usage.completion_tokens is not None
                else -1,
            )
        except PolicyDenied:
            logger.warning(
                "Model accounting settlement unavailable. The conservative charge remains."
            )


_model_actor: ContextVar[tuple[UUID | None, str, UUID | None]] = ContextVar(
    "model_actor",
    default=(None, "unspecified", None),
)


@contextmanager
def model_actor(
    actor: UUID | None, kind: str, task: UUID | None = None
) -> Iterator[None]:
    token = _model_actor.set((actor, kind, task))
    try:
        yield
    finally:
        _model_actor.reset(token)


def current_model_actor() -> tuple[UUID | None, str, UUID | None]:
    return _model_actor.get()


def reserve_model(
    actor: UUID | None,
    kind: str,
    payload: dict[str, object],
    task_id: UUID | None = None,
) -> ModelReservation | None:
    if not settings.RELEASE_GUARDS_ENABLED:
        return None
    if actor is None:
        raise PolicyDenied("model_owner_required", 503)
    day = str(int(time()) // 86400) if settings.MODEL_BUDGET_PERIOD == "day" else "run"
    prefix = f"{settings.GUARD_NAMESPACE}:model:{day}"
    global_requests, global_tokens = prefix + ":count", prefix + ":tokens"
    owner_requests, owner_tokens = f"{prefix}:{actor}:count", f"{prefix}:{actor}:tokens"
    token = uuid4().hex
    pending = f"{prefix}:reservation:{token}"
    stream = f"{settings.GUARD_NAMESPACE}:model:ledger"
    output_limit = payload.get("max_tokens")
    if not isinstance(output_limit, int) or output_limit < 1:
        raise PolicyDenied("invalid_model_budget", 503)
    # A UTF-8 byte budget plus framing headroom is conservative for this provider's
    # usual tokenizer. Keep it charged for responses without trusted usage.
    held = (
        len(json.dumps(payload.get("messages"), ensure_ascii=False).encode())
        + 512
        + output_limit
    )
    accepted = evaluate(
        MODEL_RESERVE,
        [global_requests, global_tokens, owner_requests, owner_tokens, pending, stream],
        held,
        _quota(settings.MODEL_GLOBAL_REQUESTS),
        _quota(settings.MODEL_GLOBAL_TOKENS),
        _quota(settings.MODEL_ACCOUNT_REQUESTS),
        _quota(settings.MODEL_ACCOUNT_TOKENS),
        172800 if day != "run" else 0,
        token,
        kind,
        str(actor),
        str(task_id or ""),
    )
    if not accepted:
        raise PolicyDenied("model_budget_exhausted")
    return ModelReservation(
        token, [global_tokens, owner_tokens, pending, stream], monotonic()
    )


@contextmanager
def account_model(
    actor: UUID | None,
    kind: str,
    payload: dict[str, object],
    task: UUID | None = None,
) -> Iterator[ModelReservation | None]:
    reservation = reserve_model(actor, kind, payload, task)
    try:
        yield reservation
    except BaseException:
        if reservation:
            reservation.finish("failed")
        raise
    else:
        if reservation:
            reservation.finish("completed")
