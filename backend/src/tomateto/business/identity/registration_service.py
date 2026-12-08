"""Compatibility imports for the Sprint A monolith."""

from tomateto.services.identity.business.registration_service import (
    RegistrationService as RegistrationService,
)
from tomateto.services.identity.business.registration_service import (
    normalize_email as normalize_email,
)
from tomateto.services.identity.business.registration_service import (
    validate_registration_username as validate_registration_username,
)
