import json
import os

from .paths import PROJECT_ROOT, config_path as default_config_path


ROOT_DIR = PROJECT_ROOT


def load_config(path=None):
    cfg_path = path or default_config_path()
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)

    mappings = {}
    for src, dst in cfg.get("path_mappings", {}).items():
        mappings[src] = dst if os.path.isabs(dst) else os.path.join(PROJECT_ROOT, dst)
    cfg["_resolved_mappings"] = mappings

    proj_file = cfg.get("project_file", "")
    if proj_file and not os.path.isabs(proj_file):
        proj_file = os.path.join(PROJECT_ROOT, proj_file)
    cfg["_resolved_project_file"] = proj_file

    oai = cfg.setdefault("openai", {})
    oai["base_url"] = os.environ.get("OPENAI_BASE_URL", oai.get("base_url", "https://api.openai.com/v1"))
    oai["api_key"] = os.environ.get("OPENAI_API_KEY", oai.get("api_key", ""))
    oai["model"] = os.environ.get("OPENAI_MODEL", oai.get("model", "gpt-4o-mini"))
    return cfg
