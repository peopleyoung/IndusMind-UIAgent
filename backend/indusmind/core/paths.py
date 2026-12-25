"""Project-wide path resolution, independent of package installation location."""

import os


def find_project_root(start=None):
    env_root = os.environ.get("INDUSMIND_HOME")
    if env_root and os.path.isdir(env_root):
        return os.path.abspath(env_root)

    cur = os.path.abspath(start or os.path.dirname(__file__))
    while True:
        if os.path.isdir(os.path.join(cur, "config")) and (
            os.path.isdir(os.path.join(cur, "frontend"))
            or os.path.isdir(os.path.join(cur, "backend"))
        ):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


PROJECT_ROOT = find_project_root()


def config_path():
    return os.environ.get("INDUSMIND_CONFIG") or os.path.join(PROJECT_ROOT, "config", "config.json")


def dist_dir():
    return os.path.join(PROJECT_ROOT, "frontend", "dist")


def upload_dir():
    return os.path.join(PROJECT_ROOT, "uploaded_projects")


def chat_history_file():
    return os.environ.get("INDUSMIND_CHAT_HISTORY") or os.path.join(PROJECT_ROOT, "data", "chat_history.json")
