from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore', protected_namespaces=())

    app_env: str = 'dev'
    app_secret_key: str = 'change_me'

    postgres_host: str = 'localhost'
    postgres_port: int = 5432
    postgres_db: str = 'tul_analyzer'
    postgres_user: str = 'app_user'
    postgres_password: str = 'change_me'

    model_path: str = 'data/models/pose_landmarker_full.task'

    @property
    def database_url(self) -> str:
        return (
            f'postgresql+psycopg://{self.postgres_user}:{self.postgres_password}'
            f'@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}'
        )


settings = Settings()