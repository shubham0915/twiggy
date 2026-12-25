"""Production entry point: uvicorn app.asgi:app --workers 1"""

from app.main import create_app

app = create_app()
