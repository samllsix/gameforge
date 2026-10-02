"""测试LLM客户端重试和熔断机制"""

import asyncio
import logging

import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)

from src.utils.llm_client import (
    EmptyResponseError,
    LLMClientPool,
    RetryConfig,
    CircuitBreaker,
    CircuitState,
    LLMClient,
)


class TestRetryConfig:
    """重试配置测试"""

    def test_default_values(self):
        config = RetryConfig()
        assert config.max_retries == 3
        assert config.base_delay == 1.0
        assert config.max_delay == 60.0

    def test_get_delay_increases(self):
        config = RetryConfig(base_delay=1.0, exponential_base=2.0, jitter=False)
        d0 = config.get_delay(0)
        d1 = config.get_delay(1)
        d2 = config.get_delay(2)
        assert d0 < d1 < d2

    def test_get_delay_caps_at_max(self):
        config = RetryConfig(base_delay=1.0, max_delay=5.0, exponential_base=2.0, jitter=False)
        d10 = config.get_delay(10)
        assert d10 == 5.0

    def test_get_delay_with_jitter(self):
        config = RetryConfig(base_delay=10.0, jitter=True)
        delays = [config.get_delay(0) for _ in range(100)]
        # With jitter, delays should vary
        assert len(set(delays)) > 1
        # All should be in range [5.0, 15.0] (base * (0.5 + random))
        for d in delays:
            assert 5.0 <= d <= 15.0


class TestCircuitBreaker:
    """熔断器测试"""

    @pytest.mark.asyncio
    async def test_starts_closed(self):
        cb = CircuitBreaker()
        assert cb.state == CircuitState.CLOSED
        assert await cb.can_execute() is True

    @pytest.mark.asyncio
    async def test_opens_after_threshold(self):
        cb = CircuitBreaker(failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()
        assert cb.state == CircuitState.OPEN
        assert await cb.can_execute() is False

    @pytest.mark.asyncio
    async def test_half_open_after_recovery(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
        await cb.record_failure()
        await cb.record_failure()
        assert cb.state == CircuitState.OPEN

        await asyncio.sleep(0.15)
        assert await cb.can_execute() is True
        assert cb.state == CircuitState.HALF_OPEN

    @pytest.mark.asyncio
    async def test_closes_from_half_open(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1, half_open_max_calls=2)
        # Force open
        await cb.record_failure()
        await cb.record_failure()
        await asyncio.sleep(0.15)
        await cb.can_execute()  # Transition to HALF_OPEN

        await cb.record_success()
        await cb.record_success()
        assert cb.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_success_resets_failure_count(self):
        cb = CircuitBreaker(failure_threshold=5)
        await cb.record_failure()
        await cb.record_failure()
        await cb.record_success()
        assert cb.failure_count == 0

    @pytest.mark.asyncio
    async def test_half_open_limits_calls(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.1, half_open_max_calls=2)
        await cb.record_failure()
        await asyncio.sleep(0.15)
        await cb.can_execute()  # HALF_OPEN

        # can_execute() grants permission; record_success() consumes a slot
        assert await cb.can_execute() is True
        await cb.record_success()
        assert await cb.can_execute() is True
        await cb.record_success()
        # After half_open_max_calls successes, state should be CLOSED
        assert cb.state == CircuitState.CLOSED


class TestLLMClientRetry:
    """LLMClient重试测试"""

    @pytest.fixture
    def client(self):
        config = {
            "llm": {
                "default_model": "test-model",
                "base_url": "http://test.local/v1",
                "max_retries": 2,
                "base_retry_delay": 0.01,
                "max_retry_delay": 0.1,
                "circuit_breaker_threshold": 3,
                "circuit_breaker_recovery": 60.0,
            }
        }
        with patch.dict("os.environ", {"MIMO_API_KEY": "test-key"}):
            return LLMClient(config)

    @pytest.mark.asyncio
    async def test_retry_on_failure_then_success(self, client):
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "success"

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=[Exception("fail once"), mock_response]
        )

        with patch.object(client, "_get_async_client", return_value=mock_client):
            result = await client.chat([{"role": "user", "content": "test"}])
            assert result == "success"
            assert mock_client.chat.completions.create.call_count == 2

    @pytest.mark.asyncio
    async def test_kimi_k26_temperature_is_normalized(self, client):
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "success"

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

        with patch.object(client, "_get_async_client", return_value=mock_client):
            await client.chat(
                [{"role": "user", "content": "test"}],
                model="kimi-k2.6",
                temperature=0.2,
            )

        assert mock_client.chat.completions.create.call_args.kwargs["temperature"] == 1

    @pytest.mark.asyncio
    async def test_other_kimi_models_keep_requested_temperature(self):
        config = {
            "llm": {
                "default_model": "kimi-latest",
                "base_url": "http://test.local/v1",
                "max_retries": 0,
                "base_retry_delay": 0.01,
                "max_retry_delay": 0.1,
            }
        }
        client = LLMClient(config, provider_name="kimi")
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "success"

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

        with patch.object(client, "_get_async_client", return_value=mock_client):
            await client.chat([{"role": "user", "content": "test"}], temperature=0.2)

        assert mock_client.chat.completions.create.call_args.kwargs["temperature"] == 0.2

    @pytest.mark.asyncio
    async def test_nonzero_temperature_does_not_use_cache(self):
        """Only temperature=0 requests are cacheable."""
        config = {
            "llm": {
                "default_model": "test-model",
                "base_url": "http://test.local/v1",
                "max_retries": 0,
                "base_retry_delay": 0.01,
                "max_retry_delay": 0.1,
                "cache": {"enabled": True, "ttl": 3600},
            }
        }
        client = LLMClient(config)
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "success"

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

        with patch.object(client, "_get_async_client", return_value=mock_client), \
             patch("src.utils.redis_client.cache_get", new_callable=AsyncMock) as cache_get:
            await client.chat([{"role": "user", "content": "test"}], temperature=0.2)

        cache_get.assert_not_called()

    @pytest.mark.asyncio
    async def test_retry_exhausted_raises(self, client):
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=Exception("always fail")
        )

        with patch.object(client, "_get_async_client", return_value=mock_client):
            with pytest.raises(Exception, match="always fail"):
                await client.chat([{"role": "user", "content": "test"}])
            # max_retries=2, so total calls = 3 (initial + 2 retries)
            assert mock_client.chat.completions.create.call_count == 3

    @pytest.mark.asyncio
    async def test_circuit_breaker_blocks_calls(self, client):
        # Force circuit breaker open
        for _ in range(3):
            await client.circuit_breaker.record_failure()

        with pytest.raises(RuntimeError, match="Circuit breaker OPEN"):
            await client.chat([{"role": "user", "content": "test"}])

    @pytest.mark.asyncio
    async def test_circuit_breaker_state(self, client):
        assert client.circuit_breaker.get_state() == "closed"
        for _ in range(3):
            await client.circuit_breaker.record_failure()
        assert client.circuit_breaker.get_state() == "open"


# ── M3-01~04：错误分类 / 空回复检测 / 同步路径对等 ──────────────────────────


def _http_response(status: int) -> httpx.Response:
    """构造 openai 状态类异常需要的 httpx.Response。"""
    return httpx.Response(
        status, request=httpx.Request("POST", "http://test.local/v1/chat/completions")
    )


def _status_error(cls, message: str = "boom", status: int = 400):
    return cls(message, response=_http_response(status), body=None)


def _ok_response(content: str = "success"):
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = content
    return resp


@pytest.fixture
def fast_client():
    """max_retries=2、退避 0.01s 的客户端，供分类/空回复测试快速重试。"""
    config = {
        "llm": {
            "default_model": "test-model",
            "base_url": "http://test.local/v1",
            "max_retries": 2,
            "base_retry_delay": 0.01,
            "max_retry_delay": 0.1,
            "circuit_breaker_threshold": 3,
            "circuit_breaker_recovery": 60.0,
        }
    }
    with patch.dict("os.environ", {"MIMO_API_KEY": "test-key"}):
        return LLMClient(config)


class TestErrorClassification:
    """M3-01/03：永久错误（4xx）立即抛不重试；可重试错误才退避重试。

    修复前：一律重试 4 轮 × SDK 3 轮 = 最坏 16 次请求，配错 Key 也要卡十几秒。
    """

    @pytest.mark.asyncio
    async def test_auth_error_401_not_retried(self, fast_client):
        create = AsyncMock(side_effect=_status_error(AuthenticationError, "bad key", 401))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(AuthenticationError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 1
        # 永久错误也计入熔断：配错 key 时后续调用秒失败，而不是每次都慢一轮
        assert fast_client.circuit_breaker.failure_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "cls,status",
        [
            (PermissionDeniedError, 403),
            (NotFoundError, 404),
            (BadRequestError, 400),
        ],
    )
    async def test_permanent_4xx_not_retried(self, fast_client, cls, status):
        create = AsyncMock(side_effect=_status_error(cls, "nope", status))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(cls):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 1

    @pytest.mark.asyncio
    async def test_rate_limit_retried_then_raises(self, fast_client):
        create = AsyncMock(side_effect=_status_error(RateLimitError, "slow down", 429))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(RateLimitError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        # max_retries=2 → 首次 + 2 次重试
        assert create.call_count == 3

    @pytest.mark.asyncio
    async def test_internal_error_retried_then_success(self, fast_client):
        create = AsyncMock(
            side_effect=[
                _status_error(InternalServerError, "oops", 500),
                _ok_response(),
            ]
        )
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            result = await fast_client.chat([{"role": "user", "content": "hi"}])

        assert result == "success"
        assert create.call_count == 2

    @pytest.mark.asyncio
    async def test_timeout_and_connection_errors_retried(self, fast_client):
        request = httpx.Request("POST", "http://test.local/v1/chat/completions")
        create = AsyncMock(
            side_effect=[
                APITimeoutError(request=request),
                APIConnectionError(request=request),
                _ok_response(),
            ]
        )
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            result = await fast_client.chat([{"role": "user", "content": "hi"}])

        assert result == "success"
        assert create.call_count == 3

    @pytest.mark.asyncio
    async def test_unknown_exception_still_retried(self, fast_client):
        """未分类异常保守按可重试处理（锁定 legacy 行为，防止误伤临时性故障）。"""
        create = AsyncMock(side_effect=Exception("weird failure"))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(Exception, match="weird failure"):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 3


class TestEmptyResponseDetection:
    """M3-02：空回复（HTTP 200 但正文空/None/纯空白）记 warning、计失败、可重试。

    修复前：直接 return ""，Agent 侧 _extract_json("") 得 None 后静默走模板
    降级——看着生成了，实际 LLM 没出力（假通过）。
    """

    @pytest.mark.asyncio
    async def test_empty_string_retried_then_raises(self, fast_client):
        # 每次调用都返回同一响应用 return_value；side_effect=实例会被当
        # 函数调用，side_effect=[x] 则是一次性迭代器（第二次就 StopIteration）
        create = AsyncMock(return_value=_ok_response(""))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(EmptyResponseError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 3

    @pytest.mark.asyncio
    async def test_none_content_treated_as_empty(self, fast_client):
        create = AsyncMock(return_value=_ok_response(None))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(EmptyResponseError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 3

    @pytest.mark.asyncio
    async def test_whitespace_only_treated_as_empty(self, fast_client):
        create = AsyncMock(return_value=_ok_response("   \n\t  "))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(EmptyResponseError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        assert create.call_count == 3

    @pytest.mark.asyncio
    async def test_empty_then_success_returns_content(self, fast_client):
        create = AsyncMock(side_effect=[_ok_response(""), _ok_response("real answer")])
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            result = await fast_client.chat([{"role": "user", "content": "hi"}])

        assert result == "real answer"
        assert create.call_count == 2

    @pytest.mark.asyncio
    async def test_empty_response_logs_warning_with_model(self, fast_client, caplog):
        create = AsyncMock(return_value=_ok_response(""))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with caplog.at_level(logging.WARNING, logger="GameForge.llm"):
                with pytest.raises(EmptyResponseError):
                    await fast_client.chat(
                        [{"role": "user", "content": "hi"}],
                        model="step-3.7-flash",
                        max_tokens=120,
                    )

        assert "empty_response" in caplog.text
        assert "step-3.7-flash" in caplog.text

    @pytest.mark.asyncio
    async def test_empty_response_counts_as_breaker_failure(self, fast_client):
        create = AsyncMock(return_value=_ok_response(""))
        mock_client = AsyncMock()
        mock_client.chat.completions.create = create

        with patch.object(fast_client, "_get_async_client", return_value=mock_client):
            with pytest.raises(EmptyResponseError):
                await fast_client.chat([{"role": "user", "content": "hi"}])

        # 3 次空回复 = 3 次失败，达到阈值 → 熔断打开
        assert fast_client.circuit_breaker.get_state() == "open"


class TestChatSyncParity:
    """M3-04：chat_sync 补熔断检查 + 错误分类 + 空回复检测，与异步路径对等。

    修复前：无熔断、无分类，供应商挂掉时裸重试 4 轮 + 退避，且 401 也重试。
    """

    def _sync_client(self, create):
        mock_client = MagicMock()
        mock_client.chat.completions.create = create
        return mock_client

    def test_auth_error_not_retried(self, fast_client):
        create = MagicMock(side_effect=_status_error(AuthenticationError, "bad key", 401))
        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            with pytest.raises(AuthenticationError):
                fast_client.chat_sync([{"role": "user", "content": "hi"}])

        assert create.call_count == 1

    def test_retryable_error_retried(self, fast_client):
        create = MagicMock(
            side_effect=[
                _status_error(InternalServerError, "oops", 500),
                _ok_response(),
            ]
        )
        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            result = fast_client.chat_sync([{"role": "user", "content": "hi"}])

        assert result == "success"
        assert create.call_count == 2

    def test_circuit_breaker_open_blocks_call(self, fast_client):
        create = MagicMock(return_value=_ok_response())
        for _ in range(3):
            fast_client.circuit_breaker.record_failure_sync()

        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            with pytest.raises(RuntimeError, match="Circuit breaker OPEN"):
                fast_client.chat_sync([{"role": "user", "content": "hi"}])

        create.assert_not_called()

    def test_empty_response_raises(self, fast_client):
        create = MagicMock(return_value=_ok_response(""))
        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            with pytest.raises(EmptyResponseError):
                fast_client.chat_sync([{"role": "user", "content": "hi"}])

        assert create.call_count == 3

    def test_success_records_into_breaker(self, fast_client):
        fast_client.circuit_breaker.record_failure_sync()
        fast_client.circuit_breaker.record_failure_sync()
        create = MagicMock(return_value=_ok_response())

        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            fast_client.chat_sync([{"role": "user", "content": "hi"}])

        assert fast_client.circuit_breaker.failure_count == 0

    def test_failure_opens_breaker(self, fast_client):
        create = MagicMock(side_effect=_status_error(AuthenticationError, "bad key", 401))
        with patch.object(fast_client, "_get_sync_client", return_value=self._sync_client(create)):
            for _ in range(3):
                with pytest.raises(AuthenticationError):
                    fast_client.chat_sync([{"role": "user", "content": "hi"}])

        assert fast_client.circuit_breaker.get_state() == "open"


class TestSingleRetrySource:
    """M3-01：重试策略只保留一层——关掉 SDK 内部重试，由本模块统一退避。

    修复前两层叠加：本层 4 轮 × SDK 3 轮 = 最坏 16 次请求，且 SDK 的退避
    不经过我们的 jitter/上限配置。
    """

    @pytest.mark.asyncio
    async def test_pool_client_disables_sdk_retries(self):
        pool = await LLMClientPool.get_instance()
        client = pool.get_client("http://single-retry-source.test/v1", "key")
        assert client.max_retries == 0

    def test_sync_client_disables_sdk_retries(self, fast_client):
        client = fast_client._get_sync_client()
        assert client.max_retries == 0
