from app.services.waha_watchdog import WatchdogConfig, WahaWatchdog


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeWaha:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.restart_calls = 0
        self.sent_messages = []

    def get_status(self):
        if not self.statuses:
            return "WORKING"
        value = self.statuses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def restart(self):
        self.restart_calls += 1

    def send_text(self, chat_id, message):
        self.sent_messages.append((chat_id, message))


def watchdog(client, clock, **overrides):
    config = WatchdogConfig(
        check_interval=30,
        failures_required=overrides.get("failures_required", 3),
        restart_cooldown=overrides.get("restart_cooldown", 900),
        recovery_timeout=overrides.get("recovery_timeout", 20),
        recovery_poll_interval=overrides.get("recovery_poll_interval", 5),
    )
    return WahaWatchdog(
        client,
        config,
        notification_chat_id=overrides.get("notification_chat_id", ""),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )


def test_reinicia_somente_apos_tres_falhas_consecutivas():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED", "STARTING", "WORKING"])
    monitor = watchdog(client, clock)

    monitor.check_once()
    monitor.check_once()
    assert client.restart_calls == 0

    monitor.check_once()

    assert client.restart_calls == 1
    assert monitor.consecutive_failed == 0
    assert clock.now == 10


def test_estado_working_zera_contador_de_falhas():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "WORKING", "FAILED", "FAILED"])
    monitor = watchdog(client, clock)

    for _ in range(5):
        monitor.check_once()

    assert client.restart_calls == 0
    assert monitor.consecutive_failed == 2


def test_indisponibilidade_da_api_nao_dispara_restart():
    clock = FakeClock()
    client = FakeWaha(["FAILED", RuntimeError("timeout"), "FAILED", "FAILED"])
    monitor = watchdog(client, clock)

    for _ in range(4):
        monitor.check_once()

    assert client.restart_calls == 0
    assert monitor.consecutive_failed == 2


def test_estado_diferente_de_failed_nao_dispara_restart():
    clock = FakeClock()
    client = FakeWaha(["STOPPED", "STARTING", "SCAN_QR"])
    monitor = watchdog(client, clock)

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 0
    assert monitor.consecutive_failed == 0


def test_cooldown_impede_restarts_repetidos():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED"])
    monitor = watchdog(client, clock)
    monitor.last_restart_at = clock.monotonic() - 60

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 0
    assert monitor.consecutive_failed == 0


def test_restart_sem_confirmacao_nao_repete_antes_do_cooldown():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED", "STARTING", "STARTING", "FAILED", "FAILED", "FAILED"])
    monitor = watchdog(client, clock, recovery_timeout=10)

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 1
    assert clock.now == 10

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 1


def test_notifica_falha_inicio_e_recuperacao_ao_grupo_configurado():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED", "STARTING", "WORKING"])
    monitor = watchdog(client, clock, notification_chat_id="grupo-operacional@g.us")

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 1
    assert len(client.sent_messages) == 3
    assert all(chat_id == "grupo-operacional@g.us" for chat_id, _ in client.sent_messages)
    mensagens = [message for _, message in client.sent_messages]
    assert "WAHA OFFLINE" in mensagens[0]
    assert "RECUPERAÇÃO INICIADA" in mensagens[1]
    assert "WAHA RESTABELECIDO" in mensagens[2]
    assert monitor.pending_notifications == []


def test_alertas_detectados_offline_ficam_pendentes_ate_waha_voltar():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED", "STARTING", "STARTING", "WORKING"])
    monitor = watchdog(
        client,
        clock,
        recovery_timeout=10,
        notification_chat_id="grupo-operacional@g.us",
    )

    for _ in range(3):
        monitor.check_once()

    assert client.sent_messages == []
    assert len(monitor.pending_notifications) == 3
    assert "FALHA NA RECUPERAÇÃO" in monitor.pending_notifications[2]

    monitor.check_once()

    assert len(client.sent_messages) == 4
    assert "WAHA OFFLINE" in client.sent_messages[0][1]
    assert "RECUPERAÇÃO INICIADA" in client.sent_messages[1][1]
    assert "FALHA NA RECUPERAÇÃO" in client.sent_messages[2][1]
    assert "WAHA RESTABELECIDO" in client.sent_messages[3][1]
    assert monitor.pending_notifications == []


def test_sem_grupo_configurado_nao_tenta_enviar_mensagens():
    clock = FakeClock()
    client = FakeWaha(["FAILED", "FAILED", "FAILED", "STARTING", "WORKING"])
    monitor = watchdog(client, clock)

    for _ in range(3):
        monitor.check_once()

    assert client.restart_calls == 1
    assert client.sent_messages == []
