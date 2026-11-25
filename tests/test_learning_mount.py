from pathlib import Path
import subprocess


def test_saved_vector_views_request_a_map_on_mount_without_browser():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/learning_mount.cjs'], cwd=root, check=True)


def test_dialog_reflow_and_glossary_escape_without_browser():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/modal_events.cjs'], cwd=root, check=True)


def test_trace_route_keeps_nested_dependencies_and_parallel_searches():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/trace_route_render.cjs'], cwd=root, check=True)


def test_keyboard_tooltip_survives_scroll_and_pointer_movement():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/tooltip_events.cjs'], cwd=root, check=True)


def test_wizard_next_cannot_turn_into_an_implicit_run():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/wizard_actions.cjs'], cwd=root, check=True)


def test_experiment_initial_layout_settles_before_reveal():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/initial_reveal.cjs'], cwd=root, check=True)


def test_meaning_map_uses_matching_colours_and_distinct_shapes():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/meaning_markers.cjs'], cwd=root, check=True)


def test_queue_badge_prioritises_stopped_jobs_and_keeps_zero_empty():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/queue_badge.cjs'], cwd=root, check=True)


def test_external_imports_do_not_call_local_preview_during_debounce():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/example_requests.cjs'], cwd=root, check=True)
