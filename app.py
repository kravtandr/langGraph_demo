import os
import json
from typing import TypedDict, List, Optional
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver

load_dotenv()

# Настройки LangSmith (согласно новой инструкции)
os.environ["LANGSMITH_TRACING"] = "true"
os.environ["LANGSMITH_ENDPOINT"] = "https://api.smith.langchain.com"
os.environ["LANGSMITH_PROJECT"] = "My First App"
# LANGSMITH_API_KEY должен быть в .env

# Инициализация модели (OpenAI разрешен)
llm = ChatOpenAI(model="gpt-4o-mini")

# Определение состояния графа
class State(TypedDict):
# ... (остальное без изменений)
    user_query: str
    
    needs_plan: bool
    direct_answer: Optional[str]
    
    plan: Optional[List[str]]
    plan_confirmed: bool
    
    current_step: int
    execution_log: List[str]
    
    done: bool

# --- ПРОМПТЫ (Локальные) ---

# Оставим промпты здесь для стабильности демки
ROUTER_PROMPT = """Вы — диспетчер задач. Ваша цель — решить, нужен ли для выполнения запроса пользователя пошаговый план или можно ответить сразу.

Если запрос сложный, требует нескольких действий или структурированного подхода — верните JSON: {{"needs_plan": true}}.
Если запрос простой (вопрос-ответ, приветствие, факт) — верните JSON: {{"needs_plan": false}}.

Запрос пользователя: {user_query}
Ответ в формате JSON:"""

PLANNER_PROMPT = """Вы — планировщик задач. Разработайте четкий, пошаговый план выполнения запроса пользователя.
Каждый шаг должен быть атомарным и конкретным.

Запрос пользователя: {user_query}

Верните план в формате JSON:
{{"steps": ["Шаг 1...", "Шаг 2..."]}}"""

EXECUTOR_PROMPT = """Вы — исполнитель задач. Выполните текущий шаг плана, учитывая контекст запроса и предыдущие логи выполнения.

Запрос пользователя: {user_query}
Текущий шаг: {step}
Предыдущие результаты: {logs}

Опишите результат выполнения этого шага."""

# --- УЗЛЫ (NODES) ---

def router_node(state: State):
    print("\n--- ROUTER ---")
    query = state["user_query"]
    response = llm.invoke([HumanMessage(content=ROUTER_PROMPT.format(user_query=query))])
    
    content = response.content.replace("```json", "").replace("```", "").strip()
    data = json.loads(content)
    
    return {
        "needs_plan": data["needs_plan"],
        "direct_answer": None if data["needs_plan"] else "Ожидайте, сейчас отвечу...",
        "done": False
    }

def direct_answer_node(state: State):
    print("\n--- DIRECT ANSWER ---")
    query = state["user_query"]
    response = llm.invoke([HumanMessage(content=f"Ответь на запрос кратко: {query}")])
    print(f"Ответ: {response.content}")
    return {
        "direct_answer": response.content,
        "done": True
    }

def planner_node(state: State):
    print("\n--- PLANNER ---")
    query = state["user_query"]
    response = llm.invoke([HumanMessage(content=PLANNER_PROMPT.format(user_query=query))])
    
    content = response.content.replace("```json", "").replace("```", "").strip()
    data = json.loads(content)
    
    return {
        "plan": data["steps"],
        "current_step": 0,
        "plan_confirmed": False
    }

def replanner_node(state: State):
    print("\n--- REPLANNER ---")
    return {"plan": state["plan"]}

def confirm_plan_node(state: State):
    print("\n--- CONFIRM PLAN (Waiting for user input via State) ---")
    # В серверном варианте мы не используем input(), а ждем обновления стейта
    if state.get("plan_confirmed") is True:
        return {"plan_confirmed": True}
    
    print("План требует подтверждения. Установите plan_confirmed=True в стейте.")
    return {"plan_confirmed": False}

def executor_node(state: State):
    print(f"\n--- EXECUTING STEP {state['current_step'] + 1} ---")
    step = state["plan"][state["current_step"]]
    logs = "\n".join(state["execution_log"])
    
    response = llm.invoke([HumanMessage(content=EXECUTOR_PROMPT.format(
        user_query=state["user_query"],
        step=step,
        logs=logs
    ))])
    
    print(f"Выполнено: {step}")
    new_log = f"Шаг {state['current_step'] + 1}: {step}\nРезультат: {response.content}"
    
    return {
        "execution_log": state["execution_log"] + [new_log],
        "current_step": state["current_step"] + 1
    }

def write_markdown_node(state: State):
    print("\n--- WRITING TO MARKDOWN ---")
    content = f"# User Request\n{state['user_query']}\n\n"
    content += "## Plan\n"
    for i, step in enumerate(state["plan"]):
        content += f"{i+1}. {step}\n"
    
    content += "\n## Execution Log\n"
    for log in state["execution_log"]:
        content += f"\n### {log}\n"
    
    with open("output.md", "w", encoding="utf-8") as f:
        f.write(content)
    
    print("Результат записан в output.md")
    return {"done": True}

# --- ГРАФ (GRAPH ASSEMBLY) ---

def route_after_router(state: State):
    if state["needs_plan"]:
        return "planner"
    return "direct_answer"

def route_after_confirm(state: State):
    if state.get("plan_confirmed"):
        return "executor"
    return "confirm_plan" # Остаемся здесь, пока не подтвердят

def route_after_executor(state: State):
    if state["current_step"] < len(state["plan"]):
        return "executor"
    return "write_markdown"

workflow = StateGraph(State)

workflow.add_node("router", router_node)
workflow.add_node("direct_answer", direct_answer_node)
workflow.add_node("planner", planner_node)
workflow.add_node("replanner", replanner_node)
workflow.add_node("confirm_plan", confirm_plan_node)
workflow.add_node("executor", executor_node)
workflow.add_node("write_markdown", write_markdown_node)

workflow.add_edge(START, "router")

workflow.add_conditional_edges(
    "router",
    route_after_router,
    {"planner": "planner", "direct_answer": "direct_answer"}
)

workflow.add_edge("direct_answer", END)
workflow.add_edge("planner", "replanner")
workflow.add_edge("replanner", "confirm_plan")

# Добавляем прерывание (interrupt) перед confirm_plan для Human-in-the-loop
workflow.add_conditional_edges(
    "confirm_plan",
    route_after_confirm,
    {"executor": "executor", "confirm_plan": "confirm_plan"}
)

workflow.add_conditional_edges(
    "executor",
    route_after_executor,
    {"executor": "executor", "write_markdown": "write_markdown"}
)

workflow.add_edge("write_markdown", END)

# Память для хранения состояния (Checkpoints)
checkpointer = MemorySaver()

# Компиляция с прерыванием
app = workflow.compile(
    checkpointer=checkpointer,
    interrupt_before=["confirm_plan"]
)

if __name__ == "__main__":
    print("LangGraph Demo: Planner/Executor")
    query = input("Введите ваш запрос: ")
    initial_state = {
        "user_query": query,
        "needs_plan": False,
        "direct_answer": None,
        "plan": [],
        "plan_confirmed": False,
        "current_step": 0,
        "execution_log": [],
        "done": False
    }
    
    config = {"configurable": {"thread_id": "demo-thread-1"}}
    
    # 1. Запускаем до первого прерывания
    for output in app.stream(initial_state, config=config):
        pass
    
    # 2. Проверяем, не стоим ли мы на паузе перед подтверждением
    state = app.get_state(config)
    if state.next and "confirm_plan" in state.next:
        print("\n--- ПАУЗА ДЛЯ ПОДТВЕРЖДЕНИЯ ---")
        print("Предложенный план:")
        for i, step in enumerate(state.values["plan"]):
            print(f"{i+1}. {step}")
        
        confirm = input("\nПодтверждаете выполнение? (y/n): ").strip().lower()
        
        if confirm == 'y':
            # Обновляем состояние: подтверждаем план
            app.update_state(config, {"plan_confirmed": True})
            # 3. Продолжаем выполнение с того же места
            for output in app.stream(None, config=config):
                pass
        else:
            print("Выполнение отменено пользователем.")
    
    print("\n--- РАБОТА ЗАВЕРШЕНА ---")
