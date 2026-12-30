"""Identity queries and mutations for the existing GraphQL composition root."""

from tomateto.services.identity.auth import AuthMutation, AuthQuery
from tomateto.services.identity.profile import ProfileMutation, ProfileQuery
from tomateto.services.identity.recovery import RecoveryMutation

QUERY: list[type] = [AuthQuery, ProfileQuery]
MUTATION: list[type] = [AuthMutation, RecoveryMutation, ProfileMutation]
