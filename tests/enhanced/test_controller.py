from custom_components.foxess_em.enhanced.controller import EnhancedController
from custom_components.foxess_em.enhanced.planner import PlannerInput


def snapshot():
    return PlannerInput(2, 0, 50, 2), 1


def test_controller_provider_disabled_and_listener_unsubscribe():
    calls = []
    controller = EnhancedController(True, snapshot)
    unsubscribe = controller.add_update_listener(lambda: calls.append(1))
    controller.update_callback()
    assert controller.status == "ok" and calls == [1]
    unsubscribe()
    controller.update_callback()
    assert calls == [1]
    disabled = EnhancedController(
        False, lambda: (_ for _ in ()).throw(AssertionError())
    )
    assert disabled.update_callback().status == "disabled"


def test_controller_initial_update_invokes_enabled_provider():
    calls = []

    def provider():
        calls.append(1)
        return snapshot()

    controller = EnhancedController(True, provider)
    controller.update()

    assert calls == [1]
    assert controller.status == "ok"


def test_controller_provider_error_is_diagnostic():
    controller = EnhancedController(True, lambda: (_ for _ in ()).throw(RuntimeError()))
    result = controller.update_callback()
    assert result.status == "error"
    assert result.diagnostics == ("provider_error:RuntimeError",)


def test_controller_records_evaluation_timestamp():
    controller = EnhancedController(True, snapshot)
    assert controller.last_evaluated_at is None
    controller.update()
    assert controller.last_evaluated_at is not None
    assert controller.last_evaluated_at.tzinfo is not None


def test_worker_callback_runs_provider_off_loop_and_notifies_on_loop():
    import asyncio
    import threading

    async def run():
        loop_thread = threading.get_ident()
        notified = asyncio.Event()
        provider_threads = []
        listener_threads = []

        class Hass:
            loop = asyncio.get_running_loop()

            async def async_add_executor_job(self, target):
                return await asyncio.to_thread(target)

            def async_create_task(self, coroutine):
                assert threading.get_ident() == loop_thread
                return asyncio.create_task(coroutine)

        def provider():
            provider_threads.append(threading.get_ident())
            return snapshot()

        controller = EnhancedController(True, provider, hass=Hass())

        def listener():
            listener_threads.append(threading.get_ident())
            notified.set()

        controller.add_update_listener(listener)
        await asyncio.to_thread(controller.update_callback)
        await asyncio.wait_for(notified.wait(), timeout=2)
        assert provider_threads and all(t != loop_thread for t in provider_threads)
        assert listener_threads == [loop_thread]

    asyncio.run(run())


def test_unload_during_evaluation_cannot_republish_result():
    import asyncio
    import threading

    async def run():
        entered, released = threading.Event(), threading.Event()

        class Hass:
            loop = asyncio.get_running_loop()

            async def async_add_executor_job(self, target):
                return await asyncio.to_thread(target)

        def provider():
            entered.set()
            released.wait(timeout=2)
            return snapshot()

        controller = EnhancedController(True, provider, hass=Hass())
        task = asyncio.create_task(controller.async_update_callback())
        await asyncio.to_thread(entered.wait, 2)
        controller.unload()
        released.set()
        await task
        assert controller.status == "disabled"
        assert controller.diagnostics == ("unloaded",)

    asyncio.run(run())
