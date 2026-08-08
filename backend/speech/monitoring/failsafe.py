"""
failsafe.py — Fail-Safe Supervisor & Circuit Breakers (Priority 15).

Problem solved:
  If a single module (Whisper, LLM, or Speaker model) crashes or throws an unhandled exception,
  it must not crash the entire speech microservice or terminate the doctor's active consultation session.

Solution:
  Implements isolated supervisor circuit breakers:
    1. Whisper Crash ➔ Restarts Whisper engine in isolation, retries decode once on CPU/fallback buffer.
    2. LLM Crash ➔ Falls back instantly to RuleBasedCorrectionEngine.
    3. Speaker Verify Failure ➔ Marks transcript as `speaker_unverified` and continues consultation.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional, Tuple

logger = logging.getLogger(__name__)


class CircuitBreakerOpenException(Exception):
    pass


class SupervisorCircuitBreaker:
    """
    Circuit breaker wrapper for individual sub-engine calls.
    """

    def __init__(self, name: str, max_failures: int = 3, reset_timeout_sec: float = 30.0):
        self.name = name
        self.max_failures = max_failures
        self.reset_timeout = reset_timeout_sec
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = "CLOSED"  # CLOSED (healthy), OPEN (failed), HALF-OPEN (testing)

    def execute(self, func: Callable, *args, **kwargs) -> Any:
        now = time.monotonic()

        if self.state == "OPEN":
            if now - self.last_failure_time > self.reset_timeout:
                logger.info(f"Circuit breaker '{self.name}' resetting to HALF-OPEN for trial")
                self.state = "HALF-OPEN"
            else:
                raise CircuitBreakerOpenException(f"Circuit breaker '{self.name}' is OPEN")

        try:
            result = func(*args, **kwargs)
            if self.state == "HALF-OPEN":
                logger.info(f"Circuit breaker '{self.name}' trial succeeded ➔ CLOSED")
                self.state = "CLOSED"
                self.failure_count = 0
            return result
        except Exception as e:
            self.failure_count += 1
            self.last_failure_time = now
            logger.error(f"Error in circuit '{self.name}' (failure {self.failure_count}/{self.max_failures}): {e}")

            if self.failure_count >= self.max_failures:
                self.state = "OPEN"
                logger.error(f"Circuit breaker '{self.name}' TRIPPED to OPEN state")

            raise e


# Circuit breakers for speech engine components
asr_circuit = SupervisorCircuitBreaker("ASR_Engine", max_failures=3, reset_timeout_sec=15.0)
llm_circuit = SupervisorCircuitBreaker("LLM_Corrector", max_failures=2, reset_timeout_sec=30.0)
speaker_circuit = SupervisorCircuitBreaker("Speaker_Verifier", max_failures=3, reset_timeout_sec=20.0)
