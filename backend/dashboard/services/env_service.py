import os
import json
import logging
import tempfile
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_CONFIG_PATH = (
    '/data/config/env_settings.json'
    if os.path.exists('/data')
    else str(_REPO_ROOT / 'data' / 'config' / 'env_settings.json')
)
CONFIG_PATH = os.getenv('ENV_SETTINGS_PATH', _DEFAULT_CONFIG_PATH)

SECRET_KEYS = frozenset({
    "external_pg_password",
    "oracle_password",
    "custom_llm_key",
})
REDACTED_VALUE = "********"

DEFAULT_CONFIG = {
    "labeling_source": "local",      # 'local' or 'fdalabel'
    "postgres_db": "local",          # 'local' or 'external'
    "external_pg_host": "",
    "external_pg_user": "",
    "external_pg_password": "",
    "external_pg_database": "",
    "oracle_db_env": "dev",          # 'dev' or 'tst'
    # Admin-editable Oracle override. Empty strings mean "fall back to the
    # matching FDALABEL_{DEV,TST}_* / FDALabel_* value from .env".
    "oracle_host": "",
    "oracle_port": "",
    "oracle_service": "",
    "oracle_user": "",
    "oracle_password": "",
    "ai_model_provider": os.getenv("DEFAULT_AI_MODEL", "elsa"),   # 'gemini', 'elsa', 'customized'
    "custom_llm_url": "",
    "custom_llm_key": ""
}

class EnvService:
    @staticmethod
    def get_config():
        """Reads the environment config, returning defaults if not found."""
        if not os.path.exists(CONFIG_PATH):
            default_cfg = DEFAULT_CONFIG.copy()
            default_cfg["ai_model_provider"] = os.getenv("DEFAULT_AI_MODEL", "elsa")
            return default_cfg
        
        try:
            with open(CONFIG_PATH, 'r') as f:
                config = json.load(f)
                
                # Migrate old "active_environment" formats gracefully to new schema if present
                if "active_environment" in config:
                    env = config.pop("active_environment")
                    if env == "fda":
                        config.update({"labeling_source": "fdalabel", "postgres_db": "local", "ai_model_provider": "elsa"})
                    elif env == "rapid":
                        config.update({"labeling_source": "fdalabel", "postgres_db": "external", "ai_model_provider": "rapid"})
                    else:
                        config.update({"labeling_source": "local", "postgres_db": "local", "ai_model_provider": "gemini"})

                # Fill any missing keys with defaults
                for k, v in DEFAULT_CONFIG.items():
                    if k not in config:
                        config[k] = v
                
                # ALWAYS force ai_model_provider to the env variable value
                config["ai_model_provider"] = os.getenv("DEFAULT_AI_MODEL", "elsa")
                        
                return config
        except Exception as e:
            logger.error(f"Failed to read env config: {e}")
            default_cfg = DEFAULT_CONFIG.copy()
            default_cfg["ai_model_provider"] = os.getenv("DEFAULT_AI_MODEL", "elsa")
            return default_cfg
            
    @staticmethod
    def get_setting(key):
        """Returns a specific setting from the config."""
        if key == "ai_model_provider":
            return os.getenv("DEFAULT_AI_MODEL", "elsa")
        return EnvService.get_config().get(key, DEFAULT_CONFIG.get(key))

    @staticmethod
    def redact_config(config):
        """Return a shallow copy of config with non-empty secret values masked."""
        redacted = dict(config or {})
        for key in SECRET_KEYS:
            if redacted.get(key):
                redacted[key] = REDACTED_VALUE
        return redacted

    @staticmethod
    def set_config(new_config):
        """Updates the full config and writes to disk atomically with 0600 permissions."""
        config = EnvService.get_config()

        for k in DEFAULT_CONFIG.keys():
            if k in new_config:
                val = new_config[k]
                # Preserve existing secret if caller echoes back the masked placeholder
                if k in SECRET_KEYS and val == REDACTED_VALUE:
                    continue
                config[k] = val

        config_dir = os.path.dirname(CONFIG_PATH)
        os.makedirs(config_dir, exist_ok=True)

        # Write atomically with owner-only permissions (0600) to protect stored credentials
        fd, tmp_path = tempfile.mkstemp(prefix='.env_settings.', suffix='.tmp', dir=config_dir)
        try:
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            with os.fdopen(fd, 'w') as f:
                json.dump(config, f, indent=4)
            os.replace(tmp_path, CONFIG_PATH)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        logger.info("Environment successfully updated to: %s", EnvService.redact_config(config))
        return config
