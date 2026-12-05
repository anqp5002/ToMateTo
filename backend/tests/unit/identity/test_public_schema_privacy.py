"""SDL gốc không lộ trường tài khoản riêng tư (T4, kiểm chặt theo loại type)."""

from __future__ import annotations

import re

from graphql import GraphQLInputObjectType, GraphQLNamedType, GraphQLObjectType

from tomateto.presentation.graphql.schema import schema

FORBIDDEN_EVERYWHERE = ("passwordHash", "phone")
FORBIDDEN_ON_OUTPUT = ("email", "phone", "passwordHash")


def _types() -> dict[str, GraphQLNamedType]:
    return schema._schema.type_map


def test_password_hash_and_phone_never_reach_the_sdl() -> None:
    sdl = schema.as_str()
    for name in FORBIDDEN_EVERYWHERE:
        assert re.search(rf"\b{name}\b", sdl) is None, f"{name} xuất hiện trong SDL"


def test_no_output_type_exposes_email_phone_or_password_hash() -> None:
    for type_name, graphql_type in _types().items():
        if isinstance(graphql_type, GraphQLObjectType):
            leaked = set(graphql_type.fields) & set(FORBIDDEN_ON_OUTPUT)
            assert not leaked, f"output type {type_name} lộ {sorted(leaked)}"


def test_email_only_lives_in_auth_and_recovery_inputs() -> None:
    carriers = {
        type_name
        for type_name, graphql_type in _types().items()
        if isinstance(graphql_type, GraphQLInputObjectType) and "email" in graphql_type.fields
    }
    assert carriers == {
        "RegisterInput",
        "VerifyRegistrationInput",
        "LoginInput",
        "RequestPasswordResetInput",
        "ResendResetOtpInput",
        "VerifyPasswordResetOtpInput",
    }


def test_auth_fields_and_shared_types_exist_once() -> None:
    sdl = schema.as_str()
    assert {"viewer", "register", "login", "logout"} <= set(
        re.findall(r"^  (viewer|register|login|logout)[(:]", sdl, re.MULTILINE)
    )
    for name in ("User", "PublicUser", "SuccessPayload", "AuthPayload"):
        assert len(re.findall(rf"^type {name} \{{", sdl, re.MULTILINE)) == 1
