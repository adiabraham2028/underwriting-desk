from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    JWT_SECRET: str
    LLM_PROVIDER: str = "local"


settings = Settings()
