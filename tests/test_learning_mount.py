from pathlib import Path
import subprocess


def test_saved_vector_views_request_a_map_on_mount_without_browser():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/learning_mount.cjs'], cwd=root, check=True)


def test_dialog_reflow_and_glossary_escape_without_browser():
    root = Path(__file__).resolve().parents[1]
    subprocess.run(['node', 'tests/modal_events.cjs'], cwd=root, check=True)
