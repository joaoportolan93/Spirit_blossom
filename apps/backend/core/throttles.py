"""
Throttles específicos para endpoints de autenticação e dispositivos push.
"""

from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class LoginRateThrottle(AnonRateThrottle):
    """5 tentativas de login por minuto por IP."""

    scope = "login"


class RegisterRateThrottle(AnonRateThrottle):
    """3 registros por minuto por IP."""

    scope = "register"


class PasswordResetRateThrottle(AnonRateThrottle):
    """5 tentativas de recuperação de senha por minuto por IP."""

    scope = "password_reset"


class BlockRateThrottle(UserRateThrottle):
    """10 operações de bloqueio/desbloqueio por minuto por usuário (ADR-N24)."""

    scope = "block"


class ExportDataRateThrottle(UserRateThrottle):
    """3 exportações de dados por hora por usuário (LGPD — evita abuso)."""

    scope = "export_data"


class DeleteAccountRateThrottle(UserRateThrottle):
    """3 tentativas de exclusão de conta por hora por usuário."""

    scope = "delete_account"


class DeviceRegistrationRateThrottle(UserRateThrottle):
    """20 registros de dispositivo push por hora por usuário (Onda 7a)."""

    scope = "device_registration"


class FeedFeedbackRateThrottle(UserRateThrottle):
    """60 operações de feedback no feed por minuto por usuário (Wave 11b)."""

    scope = "feed_feedback"


class FeedImpressionsRateThrottle(UserRateThrottle):
    """120 envios de impressões em lote por minuto por usuário (Wave 11b)."""

    scope = "feed_impressions"
