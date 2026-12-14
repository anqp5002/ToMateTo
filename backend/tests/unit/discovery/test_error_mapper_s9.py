"""Domain errors map to stable GraphQL codes without leaking internal errors."""

from tomateto.service_kit.domain_errors import FieldError, ValidationError
from tomateto.service_kit.errors import ErrorMapper


def test_domain_field_errors_are_exposed_safely() -> None:
    error = ValidationError("Sai dữ liệu", field_errors=(FieldError("query", "", "Quá ngắn"),))
    mapped = ErrorMapper().to_graphql_error(error)
    assert mapped.message == "Sai dữ liệu"
    assert mapped.extensions == {
        "code": "VALIDATION_FAILED",
        "fieldErrors": [{"field": "query", "code": "", "message": "Quá ngắn"}],
    }


def test_unknown_error_hides_internal_details() -> None:
    mapped = ErrorMapper().to_graphql_error(RuntimeError("internal database details"))
    assert mapped.extensions == {"code": "INTERNAL_ERROR"}
    assert "internal database details" not in mapped.message
