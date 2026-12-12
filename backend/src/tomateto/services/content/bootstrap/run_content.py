"""Legacy factory entry point for the unified application."""

from fastapi import FastAPI

from tomateto.main import app


def build_app() -> FastAPI:
    return app
