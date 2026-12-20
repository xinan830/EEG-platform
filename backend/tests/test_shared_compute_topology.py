from on_demand_fixtures import configure_api


def test_full_and_on_demand_services_share_the_same_compute_coordinator(tmp_path):
    client, _recording, windows, runs, _root = configure_api(tmp_path)
    try:
        assert runs.compute_coordinator is windows.compute_coordinator
        assert runs.compute_coordinator.snapshot()["max_active"] == 1
    finally:
        windows.close()
        windows._executor.shutdown(wait=True)
        client.close()


def test_recording_deletion_and_cache_maintenance_cover_same_services():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from app.research_workflow_wiring import bind_analysis_caches

    listeners = []
    services = {name + "_service": Mock() for name in (
        "sleep_staging", "microstates", "specparam", "entropy", "pac",
        "dynamic_connectivity", "envelope_cap", "gaussian_hmm", "source_localization",
    )}
    offline = Mock()
    state = SimpleNamespace(**services, offline_scientific_preprocessing_service=offline,
                            recording_service=SimpleNamespace(add_delete_listener=listeners.append))
    clear_all = bind_analysis_caches(SimpleNamespace(state=state))
    for listener in listeners:
        listener("removed")
    clear_all()
    offline.invalidate_recording.assert_not_called()
    offline.clear_caches.assert_called_once_with()
    for service in services.values():
        service.invalidate_recording.assert_called_once_with("removed")
        service.clear_caches.assert_called_once_with()
