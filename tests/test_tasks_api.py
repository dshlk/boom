import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from datetime import datetime

# Импортируем наше приложение и модели
from app.app_orm import app, get_db, TaskDB, Base

# ========== НАСТРОЙКА ТЕСТОВОЙ БАЗЫ ДАННЫХ ==========
# Используем SQLite в памяти для изоляции тестов
SQLALCHEMY_TEST_DATABASE_URL = "sqlite:///:memory:"

engine = create_engine(
    SQLALCHEMY_TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# Переопределяем зависимость get_db для тестов
def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

# Создаём таблицы в тестовой базе
Base.metadata.create_all(bind=engine)


# ========== ФИКСТУРЫ (подготовка данных) ==========
@pytest.fixture(scope="function")
def test_client():
    """Фикстура для тестового клиента"""
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="function")
def test_db():
    """Фикстура для тестовой базы данных"""
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="function")
def sample_tasks(test_db):
    """Фикстура для создания тестовых задач"""
    # ОЧИСТКА: удаляем все задачи перед созданием новых
    test_db.query(TaskDB).delete()
    test_db.commit()

    # Создаём тестовые задачи
    tasks = [
        TaskDB(
            title="Тестовая задача 1",
            details="Описание задачи 1",
            priority=5,
            is_done=False,
            due_date=datetime(2024, 12, 31)
        ),
        TaskDB(
            title="Выполненная задача",
            details="Эта задача уже сделана",
            priority=3,
            is_done=True,
            due_date=datetime(2024, 6, 15)
        ),
        TaskDB(
            title="Ещё одна задача",
            details="С приоритетом 1",
            priority=1,
            is_done=False,
            due_date=datetime(2024, 3, 20)
        ),
        TaskDB(
            title="Задача без дедлайна",
            details="Без due_date",
            priority=2,
            is_done=False,
            due_date=None
        ),
    ]

    for task in tasks:
        test_db.add(task)
    test_db.commit()

    for task in tasks:
        test_db.refresh(task)

    return tasks


# ========== ТЕСТЫ ==========
class TestHealthEndpoint:
    """Тесты для /health"""

    def test_health_check(self, test_client):
        """Проверка работоспособности сервиса"""
        response = test_client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "timestamp" in data


class TestCreateTask:
    """Тесты для POST /tasks"""

    def test_create_task_success(self, test_client):
        """Успешное создание задачи со всеми полями"""
        task_data = {
            "title": "Новая задача",
            "details": "Подробное описание",
            "priority": 4,
            "is_done": False,
            "due_date": "2024-12-31"
        }

        response = test_client.post("/tasks", json=task_data)

        assert response.status_code == 201
        data = response.json()
        assert data["title"] == task_data["title"]
        assert data["details"] == task_data["details"]
        assert data["priority"] == task_data["priority"]
        assert data["is_done"] == task_data["is_done"]
        assert data["due_date"] == task_data["due_date"]
        assert "id" in data
        assert "created_at" in data
        assert "updated_at" in data

    def test_create_task_minimal(self, test_client):
        """Создание задачи с минимальными данными"""
        task_data = {
            "title": "Минимальная задача"
        }

        response = test_client.post("/tasks", json=task_data)

        assert response.status_code == 201
        data = response.json()
        assert data["title"] == "Минимальная задача"
        assert data["details"] == ""  # значение по умолчанию
        assert data["priority"] == 1  # значение по умолчанию
        assert data["is_done"] == False  # значение по умолчанию
        assert data["due_date"] is None

    def test_create_task_validation_error(self, test_client):
        """Ошибки валидации при создании"""
        # Слишком короткий title
        response = test_client.post("/tasks", json={"title": ""})
        assert response.status_code == 422  # FastAPI validation error

        # Некорректный priority (вне диапазона)
        response = test_client.post("/tasks", json={
            "title": "Задача",
            "priority": 10  # должно быть 1-5
        })
        assert response.status_code == 422

        # Некорректный формат даты
        response = test_client.post("/tasks", json={
            "title": "Задача",
            "due_date": "2024-13-45"  # неверная дата
        })
        assert response.status_code == 422


class TestGetTasks:
    """Тесты для GET /tasks (список с фильтрами)"""

    def test_get_all_tasks(self, test_client, sample_tasks):
        """Получение всех задач"""
        response = test_client.get("/tasks")

        assert response.status_code == 200
        data = response.json()
        assert len(data) == len(sample_tasks)

    def test_filter_by_is_done(self, test_client, sample_tasks):
        """Фильтрация по статусу выполнения"""
        # Только выполненные
        response = test_client.get("/tasks?is_done=true")
        assert response.status_code == 200
        data = response.json()
        assert all(task["is_done"] for task in data)
        assert len(data) == 1  # у нас только 1 выполненная задача

        # Только невыполненные
        response = test_client.get("/tasks?is_done=false")
        assert response.status_code == 200
        data = response.json()
        assert all(not task["is_done"] for task in data)

    def test_filter_by_priority(self, test_client, sample_tasks):
        """Фильтрация по приоритету"""
        response = test_client.get("/tasks?priority=5")

        assert response.status_code == 200
        data = response.json()
        assert all(task["priority"] == 5 for task in data)
        assert len(data) == 1

    def test_search_by_text(self, test_client, sample_tasks):
        """Поиск по тексту (поле q)"""
        response = test_client.get("/tasks?q=Выполненная")

        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert "Выполненная" in data[0]["title"]

    def test_filter_by_due_date(self, test_client, sample_tasks):
        """Фильтрация по дате выполнения"""
        # Задачи до 2024-07-01
        response = test_client.get("/tasks?due_before=2024-07-01")
        assert response.status_code == 200

        # Задачи после 2024-01-01
        response = test_client.get("/tasks?due_after=2024-01-01")
        assert response.status_code == 200

    def test_sorting(self, test_client, sample_tasks):
        """Сортировка"""
        # Сортировка по priority по убыванию
        response = test_client.get("/tasks?sort=priority&order=desc")
        assert response.status_code == 200
        data = response.json()
        priorities = [task["priority"] for task in data]
        assert priorities == sorted(priorities, reverse=True)

        # Сортировка по priority по возрастанию
        response = test_client.get("/tasks?sort=priority&order=asc")
        assert response.status_code == 200
        data = response.json()
        priorities = [task["priority"] for task in data]
        assert priorities == sorted(priorities)

    def test_invalid_sort_parameters(self, test_client):
        """Некорректные параметры сортировки"""
        # Неверное поле для сортировки
        response = test_client.get("/tasks?sort=invalid_field&order=asc")
        assert response.status_code == 400

        # Неверный порядок сортировки
        response = test_client.get("/tasks?sort=priority&order=invalid_order")
        assert response.status_code == 400


class TestGetSingleTask:
    """Тесты для GET /tasks/{id}"""

    def test_get_existing_task(self, test_client, sample_tasks):
        """Получение существующей задачи"""
        task_id = sample_tasks[0].id

        response = test_client.get(f"/tasks/{task_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == task_id
        assert data["title"] == sample_tasks[0].title

    def test_get_nonexistent_task(self, test_client):
        """Получение несуществующей задачи"""
        response = test_client.get("/tasks/999999")

        assert response.status_code == 404
        data = response.json()
        assert "detail" in data
        assert "not found" in data["detail"].lower()

    def test_invalid_task_id_format(self, test_client):
        """Некорректный формат ID"""
        response = test_client.get("/tasks/not_a_number")

        assert response.status_code == 422  # FastAPI validation error


class TestUpdateTask:
    """Тесты для PUT /tasks/{id}"""

    def test_update_task_partial(self, test_client, sample_tasks):
        """Частичное обновление задачи"""
        task_id = sample_tasks[0].id
        update_data = {
            "is_done": True,
            "priority": 2
        }

        response = test_client.put(f"/tasks/{task_id}", json=update_data)

        assert response.status_code == 200
        data = response.json()
        assert data["is_done"] == update_data["is_done"]
        assert data["priority"] == update_data["priority"]
        assert data["title"] == sample_tasks[0].title  # не менялось

        # Проверяем, что updated_at изменился
        old_updated = sample_tasks[0].updated_at.isoformat()
        assert data["updated_at"] != old_updated

    def test_update_task_validation_error(self, test_client, sample_tasks):
        """Ошибки валидации при обновлении"""
        task_id = sample_tasks[0].id

        # Некорректный priority
        response = test_client.put(f"/tasks/{task_id}", json={"priority": 10})
        assert response.status_code == 422

        # Слишком короткий title
        response = test_client.put(f"/tasks/{task_id}", json={"title": ""})
        assert response.status_code == 422

    def test_update_nonexistent_task(self, test_client):
        """Обновление несуществующей задачи"""
        response = test_client.put("/tasks/999999", json={"title": "Новое название"})

        assert response.status_code == 404

    def test_update_no_data(self, test_client, sample_tasks):
        """Обновление без данных"""
        task_id = sample_tasks[0].id

        response = test_client.put(f"/tasks/{task_id}", json={})

        assert response.status_code == 400


class TestDeleteTask:
    """Тесты для DELETE /tasks/{id}"""

    def test_delete_existing_task(self, test_client, sample_tasks):
        """Удаление существующей задачи"""
        task_id = sample_tasks[0].id

        # Удаляем
        response = test_client.delete(f"/tasks/{task_id}")
        assert response.status_code == 204

        # Проверяем, что задача удалена
        response = test_client.get(f"/tasks/{task_id}")
        assert response.status_code == 404

    def test_delete_nonexistent_task(self, test_client):
        """Удаление несуществующей задачи"""
        response = test_client.delete("/tasks/999999")

        assert response.status_code == 404


# Запуск тестов (если файл запускается напрямую)
if __name__ == "__main__":
    pytest.main([__file__, "-v"])