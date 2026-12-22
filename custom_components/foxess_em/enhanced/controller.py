"""Read-only composition controller for enhanced shadow mode."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .planner import PlannerInput
from .shadow import ShadowResult, compare_shadow

Provider = Callable[
    [], tuple[PlannerInput, float] | tuple[PlannerInput, Callable[[], float]]
]


@dataclass
class EnhancedController:
    """Obtain snapshots, calculate diagnostics, and notify read-only listeners."""

    enabled: bool
    provider: Provider | None = None
    hass: Any | None = None
    result: ShadowResult = field(default_factory=ShadowResult)
    last_evaluated_at: datetime | None = field(default=None, init=False)
    _unloaded: bool = field(default=False, init=False)
    _evaluation_lock: asyncio.Lock = field(
        default_factory=asyncio.Lock, init=False, repr=False
    )
    _task: asyncio.Task | None = field(default=None, init=False, repr=False)
    _update_listeners: list[Callable[[], None] | Any] = field(
        default_factory=list, repr=False
    )

    def add_update_listener(
        self, listener: Callable[[], None] | Any
    ) -> Callable[[], None]:
        self._update_listeners.append(listener)
        removed = False

        def unsubscribe() -> None:
            nonlocal removed
            if not removed:
                removed = True
                if listener in self._update_listeners:
                    self._update_listeners.remove(listener)

        return unsubscribe

    def update_callback(self) -> ShadowResult:
        if self._unloaded:
            return self.result
        if self.hass is not None:
            # Upstream controllers may invoke listeners from executor threads.
            self.hass.loop.call_soon_threadsafe(self._schedule_update)
            return self.result
        self.update()
        self._notify_listeners()
        return self.result

    def _schedule_update(self) -> None:
        """Run on HA's loop; coalesce bursts while an evaluation is in flight."""
        if (
            self.hass is not None
            and not self._unloaded
            and (self._task is None or self._task.done())
        ):
            self._task = self.hass.async_create_task(self.async_update_callback())

    async def async_update_callback(self) -> ShadowResult:
        """Compute off-loop, then publish one complete result on HA's loop."""
        if self.hass is None:
            return self.update_callback()
        async with self._evaluation_lock:
            if self._unloaded:
                return self.result
            result = await self.hass.async_add_executor_job(self._evaluate)
            if not self._unloaded:
                self.result = result
                self.last_evaluated_at = datetime.now(timezone.utc)
                self._notify_listeners()
            return self.result

    def _notify_listeners(self) -> None:
        for listener in tuple(self._update_listeners):
            try:
                listener() if callable(listener) else listener.update_callback()
            except Exception:
                continue

    def update(
        self,
        planner_input: PlannerInput | None = None,
        legacy_target: float | Callable[[], float] | None = None,
        **kwargs: Any,
    ) -> ShadowResult:
        if not self._unloaded:
            result = self._evaluate(planner_input, legacy_target, **kwargs)
            if not self._unloaded:
                self.result = result
                self.last_evaluated_at = datetime.now(timezone.utc)
        return self.result

    def _evaluate(
        self,
        planner_input: PlannerInput | None = None,
        legacy_target: float | Callable[[], float] | None = None,
        **kwargs: Any,
    ) -> ShadowResult:
        """Return worker-local results; never mutate published HA sensor state."""
        if not self.enabled:
            return compare_shadow(None, enabled=False)
        try:
            if planner_input is None:
                if self.provider is None:
                    return ShadowResult(
                        status="unavailable", diagnostics=("provider_unavailable",)
                    )
                planner_input, legacy_target = self.provider()
            result = compare_shadow(legacy_target, planner_input, **kwargs)
            provider_diagnostics = tuple(getattr(self.provider, "last_diagnostics", ()))
            if provider_diagnostics:
                result = ShadowResult(
                    result.enhanced_target_kwh,
                    result.charge_required_kwh,
                    result.reserve_kwh,
                    result.status,
                    result.legacy_delta_kwh,
                    result.diagnostics + provider_diagnostics,
                )
            return result
        except Exception as err:
            if hasattr(err, "diagnostics"):
                return ShadowResult(
                    status="unavailable", diagnostics=tuple(err.diagnostics)
                )
            return ShadowResult(
                status="error", diagnostics=(f"provider_error:{type(err).__name__}",)
            )

    def unload(self) -> None:
        self._unloaded = True
        self._update_listeners.clear()
        self.result = ShadowResult(status="disabled", diagnostics=("unloaded",))

    @property
    def status(self):
        return self.result.status

    @property
    def enhanced_target_kwh(self):
        return self.result.enhanced_target_kwh

    @property
    def charge_required_kwh(self):
        return self.result.charge_required_kwh

    @property
    def reserve_kwh(self):
        return self.result.reserve_kwh

    @property
    def legacy_delta_kwh(self):
        return self.result.legacy_delta_kwh

    @property
    def diagnostics(self):
        return self.result.diagnostics
