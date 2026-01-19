#!/usr/bin/env python
from fastapi import FastAPI
from langserve import add_routes
from app import app as graph_app
import uvicorn

# Создаем FastAPI приложение
server = FastAPI(
    title="LangGraph Planner Server",
    version="1.0",
    description="API для системы планирования и выполнения задач на базе LangGraph",
)

# Добавляем маршруты LangServe для нашего графа
# Это автоматически создаст эндпоинты /invoke, /stream и даже UI /playground
add_routes(
    server,
    graph_app,
    path="/planner",
)

if __name__ == "__main__":
    print("--- ЗАПУСК СЕРВЕРА LANGSERVE ---")
    print("Playground доступен по адресу: http://localhost:8000/planner/playground")
    uvicorn.run(server, host="localhost", port=8000)

