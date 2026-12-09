"""
Configurações da aplicação, lidas de variáveis de ambiente.
Nunca colocar senha/secret fixo aqui no código.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_base_url: str = "http://localhost:8000"
    app_name: str = "Chamados Cematel"
    database_url: str
    legacy_database_url: str
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    environment: str = "development"
    anexos_dir: str = "/app/anexos"

    # WAHA (notificações WhatsApp)
    waha_api_url: str = "http://waha:3000"
    waha_api_key: str = ""
    waha_sessao: str = "default"
    waha_grupo_id: str = ""
    waha_grupo_diretoria_id: str = ""
    # Grupo exclusivo de ADMIN/TÉCNICOS para alertas de infraestrutura.
    waha_grupo_monitoramento_id: str = ""

    pacotevicio_api_key: str = ""

    # Monitoramento remoto (SSH).
    monitor_ssh_host: str = ""
    monitor_ssh_port: int = 30022
    monitor_ssh_user: str = ""
    monitor_ssh_key: str = ""
    monitor_ssh_known_hosts: str = ""
    monitor_ssh_key_passphrase: str = ""
    monitor_poll_interval: int = 5

    # Prometheus (somente leitura)
    prometheus_url: str = "http://10.42.1.1:9095"

    # MONITOR_PANIC_PASSWORD é apenas a credencial inicial (bootstrap).
    # Depois da primeira inicialização, a senha vigente fica cifrada no banco.
    monitor_panic_password: str = ""
    monitor_panic_encryption_key: str = ""
    monitor_panic_script: str = ""
    monitor_panic_sudo: bool = True

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cookie_secure(self) -> bool:
        return self.environment == "production"


settings = Settings()
