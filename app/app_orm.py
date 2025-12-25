from fastapi import FastAPI, HTTPException, Depends, Query
from sqlalchemy import create_engine, Column, Integer, String, Boolean, DateTime, func
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from pydantic import BaseModel, Field, validator
from datetime import datetime, date
from typing import Optional, List
import logging

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ========== НАСТРОЙКА БАЗЫ ДАННЫХ ==========
SQLALCHEMY_DATABASE_URL = "sqlite:///./lab.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ========== МОДЕЛЬ БАЗЫ ДАННЫХ (Task) ==========
class TaskDB(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(100), nullable=False)
    details = Column(String(500), default="")
    priority = Column(Integer, default=1)  # 1-5, где 5 - наивысший
    is_done = Column(Boolean, default=False)
    due_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

# Создаем таблицы
Base.metadata.create_all(bind=engine)

# ========== PYDANTIC МОДЕЛИ (СХЕМЫ) ==========
class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=100)
    details: Optional[str] = Field("", max_length=500)
    priority: Optional[int] = Field(1, ge=1, le=5)
    is_done: Optional[bool] = False
    due_date: Optional[date] = None

    @validator('title')
    def title_not_empty(cls, v):
        if len(v.strip()) == 0:
            raise ValueError('Title cannot be empty')
        return v.strip()

class TaskUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=100)
    details: Optional[str] = Field(None, max_length=500)
    priority: Optional[int] = Field(None, ge=1, le=5)
    is_done: Optional[bool] = None
    due_date: Optional[date] = None

    @validator('title')
    def title_not_empty(cls, v):
        if v is not None and len(v.strip()) == 0:
            raise ValueError('Title cannot be empty')
        return v.strip() if v else v

class TaskResponse(BaseModel):
    id: int
    title: str
    details: str
    priority: int
    is_done: bool
    due_date: Optional[date]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

# ========== ЗАВИСИМОСТИ ==========
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ========== СОЗДАЕМ FASTAPI ПРИЛОЖЕНИЕ ==========
app = FastAPI(title="TODO API", version="1.0.0")

# ========== ЭНДПОИНТЫ ==========
@app.get("/health", tags=["Health"])
def health_check():
    """Проверка работоспособности сервиса"""
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}

@app.post("/tasks", response_model=TaskResponse, status_code=201, tags=["Tasks"])
def create_task(task: TaskCreate, db: Session = Depends(get_db)):
    """Создание новой задачи"""
    logger.info(f"Creating task: {task.title}")
    db_task = TaskDB(**task.dict())
    db.add(db_task)
    db.commit()
    db.refresh(db_task)
    return db_task

@app.get("/tasks", response_model=List[TaskResponse], tags=["Tasks"])
def read_tasks(
    q: Optional[str] = Query(None, description="Поиск по title и details"),
    is_done: Optional[bool] = Query(None, description="Фильтр по статусу выполнения"),
    priority: Optional[int] = Query(None, ge=1, le=5, description="Фильтр по приоритету (1-5)"),
    due_before: Optional[date] = Query(None, description="Задачи до указанной даты"),
    due_after: Optional[date] = Query(None, description="Задачи после указанной даты"),
    sort: str = Query("created_at", description="Поле для сортировки (created_at, due_date, priority)"),
    order: str = Query("desc", description="Порядок сортировки (asc или desc)"),
    db: Session = Depends(get_db)
):
    """Получение списка задач с фильтрацией и сортировкой"""
    query = db.query(TaskDB)

    # Применяем фильтры
    if q:
        query = query.filter(TaskDB.title.contains(q) | TaskDB.details.contains(q))
    if is_done is not None:
        query = query.filter(TaskDB.is_done == is_done)
    if priority is not None:
        query = query.filter(TaskDB.priority == priority)
    if due_before:
        query = query.filter(TaskDB.due_date <= due_before)
    if due_after:
        query = query.filter(TaskDB.due_date >= due_after)

    # Проверяем корректность параметров сортировки
    valid_sort_fields = ["created_at", "due_date", "priority", "title"]
    if sort not in valid_sort_fields:
        raise HTTPException(status_code=400, detail=f"Invalid sort field. Choose from {valid_sort_fields}")

    if order not in ["asc", "desc"]:
        raise HTTPException(status_code=400, detail="Order must be 'asc' or 'desc'")

    # Применяем сортировку
    sort_column = getattr(TaskDB, sort)
    if order == "desc":
        sort_column = sort_column.desc()
    query = query.order_by(sort_column)

    tasks = query.all()
    logger.info(f"Retrieved {len(tasks)} tasks")
    return tasks

@app.get("/tasks/{task_id}", response_model=TaskResponse, tags=["Tasks"])
def read_task(task_id: int, db: Session = Depends(get_db)):
    """Получение задачи по ID"""
    db_task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return db_task

@app.put("/tasks/{task_id}", response_model=TaskResponse, tags=["Tasks"])
def update_task(task_id: int, task_update: TaskUpdate, db: Session = Depends(get_db)):
    """Обновление задачи"""
    db_task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    # Получаем только переданные поля
    update_data = task_update.dict(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=400, detail="No data provided for update")

    # Обновляем поля
    for field, value in update_data.items():
        setattr(db_task, field, value)

    db_task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(db_task)
    logger.info(f"Updated task {task_id}")
    return db_task

@app.delete("/tasks/{task_id}", status_code=204, tags=["Tasks"])
def delete_task(task_id: int, db: Session = Depends(get_db)):
    """Удаление задачи"""
    db_task = db.query(TaskDB).filter(TaskDB.id == task_id).first()
    if db_task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    db.delete(db_task)
    db.commit()
    logger.info(f"Deleted task {task_id}")
    return None

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)