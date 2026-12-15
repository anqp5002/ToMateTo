"""Identity queries and mutations for the existing GraphQL composition root."""

from tomateto.services.identity.auth import AuthMutation, AuthQuery
from tomateto.services.identity.recovery import RecoveryMutation

QUERY: list[type] = [AuthQuery]
MUTATION: list[type] = [AuthMutation, RecoveryMutation]
