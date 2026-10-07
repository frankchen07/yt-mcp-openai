from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://ytmcp:ytmcp@localhost:5432/ytmcp"

    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_provider: str = "local"

    whisper_model_size: str = "base"
    transcription_provider: str = "local"

    mcp_transport: str = "streamable-http"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8000

    scratch_dir: str = "/data/scratch"


settings = Settings()
