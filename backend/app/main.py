from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

import asyncpg
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from redis.asyncio import Redis


Difficulty = Literal["easy", "medium", "hard"]
Category = Literal["상식", "정처기"]
RoomStatus = Literal["waiting", "playing", "finished"]
Gender = Literal["male", "female"]
REVEAL_DELAY_SECONDS = 5


class User(BaseModel):
    id: str
    username: str = Field(min_length=3, max_length=20)
    nickname: str = Field(min_length=1, max_length=20)
    gender: Gender


class AuthRequest(BaseModel):
    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=4, max_length=64)
    nickname: str | None = Field(default=None, min_length=1, max_length=20)
    gender: Gender | None = None


class AuthResponse(BaseModel):
    token: str
    user: User


class PresenceResponse(BaseModel):
    users: list[User]


class Player(BaseModel):
    id: str
    nickname: str = Field(min_length=1, max_length=20)
    gender: Gender
    is_host: bool = False
    is_ready: bool = False


class Question(BaseModel):
    id: int | None = None
    prompt: str
    choices: list[str]
    answer: str
    explanation: str


class PublicQuestion(BaseModel):
    prompt: str
    choices: list[str]
    explanation: str | None = None


class SubmissionResult(BaseModel):
    answer: str
    is_correct: bool


class ChatMessage(BaseModel):
    id: str
    user_id: str
    nickname: str
    body: str = Field(min_length=1, max_length=300)
    created_at: datetime


class RoomSettings(BaseModel):
    category: Category
    difficulty: Difficulty = "easy"
    time_limit: int = Field(ge=5, le=120)
    max_players: int = Field(ge=2, le=8)
    question_count: int = Field(ge=1, le=20)


class RoomRound(BaseModel):
    number: int
    question: Question
    started_at: datetime
    ends_at: datetime
    submissions: dict[str, str] = Field(default_factory=dict)
    revealed: bool = False


class Room(BaseModel):
    id: str
    title: str = Field(min_length=1, max_length=50)
    host_id: str
    status: RoomStatus = "waiting"
    settings: RoomSettings
    players: list[Player]
    scores: dict[str, int] = Field(default_factory=dict)
    round_number: int = 0
    current_round: RoomRound | None = None
    used_question_ids: list[int] = Field(default_factory=list)
    chat_messages: list[ChatMessage] = Field(default_factory=list)
    auto_advance_scheduled: bool = False
    created_at: datetime


class RoomSummary(BaseModel):
    id: str
    title: str
    host_id: str
    status: RoomStatus
    settings: RoomSettings
    players: list[Player]
    scores: dict[str, int]
    round_number: int
    created_at: datetime
    has_active_round: bool


class RoomDetail(BaseModel):
    id: str
    title: str
    host_id: str
    status: RoomStatus
    settings: RoomSettings
    players: list[Player]
    scores: dict[str, int]
    round_number: int
    created_at: datetime
    current_round: PublicQuestion | None
    started_at: datetime | None
    ends_at: datetime | None
    revealed_answer: str | None
    revealed_explanation: str | None
    submissions: dict[str, SubmissionResult]
    chat_messages: list[ChatMessage]


class CreateRoomRequest(BaseModel):
    title: str = Field(min_length=1, max_length=50)
    category: Category
    difficulty: Difficulty = "easy"
    time_limit: int = Field(ge=5, le=120)
    max_players: int = Field(ge=2, le=8)
    question_count: int = Field(ge=1, le=20)


class GenerateQuestionRequest(BaseModel):
    category: Category
    difficulty: Difficulty = "easy"


class SubmitAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=200)


class SendChatRequest(BaseModel):
    body: str = Field(min_length=1, max_length=300)


class UserRecord(BaseModel):
    user: User
    password: str


class QuestionGenerator:
    def __init__(self) -> None:
        self._api_key = os.getenv("OPENAI_API_KEY")
        self._model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

    async def generate(self, category: str, difficulty: Difficulty) -> Question:
        if self._api_key:
            try:
                return await self._generate_with_openai(category, difficulty)
            except Exception:
                pass
        return self._fallback_question(category, difficulty)

    async def _generate_with_openai(
        self,
        category: str,
        difficulty: Difficulty,
    ) -> Question:
        import httpx

        prompt = (
            "Create one Korean multiple-choice quiz question as JSON only. "
            "Use keys prompt, choices, answer, explanation. "
            f"Category: {category}. Difficulty: {difficulty}. "
            "Return exactly four choices and one correct answer."
        )
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                "https://api.openai.com/v1/responses",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={"model": self._model, "input": prompt},
            )
            response.raise_for_status()
            payload = response.json()
            text = payload["output"][0]["content"][0]["text"]
            return Question(**json.loads(text))

    def _fallback_question(self, category: str, difficulty: Difficulty) -> Question:
        templates = {
            "easy": Question(
                prompt=f"{category} 분야 문제: 대한민국의 수도는 어디인가요?",
                choices=["부산", "서울", "인천", "대전"],
                answer="서울",
                explanation="대한민국의 수도는 서울입니다.",
            ),
            "medium": Question(
                prompt=f"{category} 분야 문제: HTTP 상태 코드 404는 무엇을 의미하나요?",
                choices=["권한 없음", "서버 내부 오류", "리소스를 찾을 수 없음", "요청 성공"],
                answer="리소스를 찾을 수 없음",
                explanation="404는 요청한 리소스를 찾을 수 없다는 뜻입니다.",
            ),
            "hard": Question(
                prompt=f"{category} 분야 문제: 이진 탐색의 평균 시간 복잡도는 무엇인가요?",
                choices=["O(1)", "O(log n)", "O(n)", "O(n log n)"],
                answer="O(log n)",
                explanation="정렬된 배열에서 이진 탐색은 평균적으로 O(log n)입니다.",
            ),
        }
        return templates[difficulty]


class QuestionRepository:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._pool: asyncpg.Pool | None = None
        self._seed_dir = Path(__file__).parent

    async def connect(self) -> None:
        last_error: Exception | None = None
        for _ in range(20):
            try:
                self._pool = await asyncpg.create_pool(
                    self._database_url,
                    min_size=1,
                    max_size=5,
                )
                break
            except Exception as error:
                last_error = error
                await asyncio.sleep(1)
        if self._pool is None:
            raise RuntimeError("Failed to connect to PostgreSQL") from last_error
        await self._create_schema()
        await self._seed_if_empty()

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    async def fetch_question(
        self,
        category: Category,
        difficulty: Difficulty,
        exclude_ids: list[int],
    ) -> Question | None:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            record = await conn.fetchrow(
                """
                SELECT id, prompt, choices, answer, explanation
                FROM quiz_questions
                WHERE category = $1
                  AND NOT (id = ANY($2::int[]))
                ORDER BY random()
                LIMIT 1
                """,
                category,
                exclude_ids,
            )
            if record is None:
                record = await conn.fetchrow(
                    """
                    SELECT id, prompt, choices, answer, explanation
                    FROM quiz_questions
                    WHERE category = $1
                    ORDER BY random()
                    LIMIT 1
                    """,
                    category,
                )
            if record is None:
                return None
            choices = record["choices"]
            if isinstance(choices, str):
                choices = json.loads(choices)
            return Question(
                id=record["id"],
                prompt=record["prompt"],
                choices=choices,
                answer=record["answer"],
                explanation=record["explanation"],
            )

    async def _create_schema(self) -> None:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quiz_questions (
                    id SERIAL PRIMARY KEY,
                    category TEXT NOT NULL,
                    difficulty TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    choices JSONB NOT NULL,
                    answer TEXT NOT NULL,
                    explanation TEXT NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS quiz_questions_unique_prompt_idx
                ON quiz_questions (category, difficulty, prompt)
                """
            )

    async def _seed_if_empty(self) -> None:
        pool = self._require_pool()
        async with pool.acquire() as conn:
            questions: list[dict] = []
            for seed_path in sorted(self._seed_dir.glob("seed_questions*.json")):
                with seed_path.open("r", encoding="utf-8") as file:
                    questions.extend(json.load(file))
            await conn.executemany(
                """
                INSERT INTO quiz_questions (category, difficulty, prompt, choices, answer, explanation)
                VALUES ($1, $2, $3, $4::jsonb, $5, $6)
                ON CONFLICT (category, difficulty, prompt) DO NOTHING
                """,
                [
                    (
                        question["category"],
                        question["difficulty"],
                        question["prompt"],
                        json.dumps(question["choices"], ensure_ascii=False),
                        question["answer"],
                        question["explanation"],
                    )
                    for question in questions
                ],
            )

    def _require_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("Question repository not initialized")
        return self._pool


class ConnectionGroup:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def discard(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    def all(self) -> list[WebSocket]:
        return list(self._connections)


class ConnectionManager:
    def __init__(self) -> None:
        self._lobby = ConnectionGroup()
        self._rooms: dict[str, ConnectionGroup] = {}
        self._lock = asyncio.Lock()

    async def connect_lobby(self, websocket: WebSocket) -> None:
        async with self._lock:
            await self._lobby.connect(websocket)

    async def disconnect_lobby(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._lobby.discard(websocket)

    async def connect_room(self, room_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            group = self._rooms.setdefault(room_id, ConnectionGroup())
            await group.connect(websocket)

    async def disconnect_room(self, room_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            group = self._rooms.get(room_id)
            if group is None:
                return
            group.discard(websocket)
            if not group.all():
                self._rooms.pop(room_id, None)

    async def broadcast_lobby(self, rooms: list[RoomSummary]) -> None:
        payload = {
            "type": "rooms_snapshot",
            "rooms": [room.model_dump(mode="json") for room in rooms],
        }
        async with self._lock:
            targets = self._lobby.all()
        await self._broadcast(targets, payload)

    async def broadcast_room(self, room_id: str, room: RoomDetail) -> None:
        payload = {"type": "room_snapshot", "room": room.model_dump(mode="json")}
        async with self._lock:
            group = self._rooms.get(room_id)
            targets = [] if group is None else group.all()
        await self._broadcast(targets, payload)

    async def broadcast_room_deleted(self, room_id: str) -> None:
        payload = {"type": "room_deleted", "room_id": room_id}
        async with self._lock:
            group = self._rooms.get(room_id)
            targets = [] if group is None else group.all()
        await self._broadcast(targets, payload)

    async def _broadcast(self, targets: list[WebSocket], payload: dict) -> None:
        for target in targets:
            try:
                await target.send_json(payload)
            except Exception:
                pass


class RedisAuthStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def seed_default_admin(self) -> None:
        if await self._redis.exists("user:username:admin"):
            return
        admin = User(id=uuid4().hex, username="admin", nickname="admin", gender="male")
        record = UserRecord(user=admin, password="admin1234")
        await self._save_user_record(record)

    async def register(self, payload: AuthRequest) -> AuthResponse:
        if payload.nickname is None:
            raise HTTPException(status_code=400, detail="Nickname is required")
        if payload.gender is None:
            raise HTTPException(status_code=400, detail="Gender is required")
        if await self._redis.exists(f"user:username:{payload.username}"):
            raise HTTPException(status_code=400, detail="Username already exists")

        user = User(
            id=uuid4().hex,
            username=payload.username,
            nickname=payload.nickname,
            gender=payload.gender,
        )
        record = UserRecord(user=user, password=payload.password)
        await self._save_user_record(record)
        token = uuid4().hex
        await self._save_session(token, user.id)
        return AuthResponse(token=token, user=user)

    async def login(self, payload: AuthRequest) -> AuthResponse:
        raw = await self._redis.get(f"user:username:{payload.username}")
        if raw is None:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        record = UserRecord.model_validate_json(raw)
        if record.password != payload.password:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        token = uuid4().hex
        await self._save_session(token, record.user.id)
        return AuthResponse(token=token, user=record.user)

    async def logout(self, token: str | None) -> None:
        if token is None:
            return
        await self._redis.delete(f"session:{token}")
        await self._redis.srem("sessions:index", token)

    async def list_online_users(self) -> list[User]:
        tokens = await self._redis.smembers("sessions:index")
        user_ids = set()
        for token in tokens:
            user_id = await self._redis.get(f"session:{token}")
            if user_id:
                user_ids.add(user_id)

        users: list[User] = []
        for user_id in user_ids:
            raw = await self._redis.get(f"user:id:{user_id}")
            if raw is not None:
                users.append(User.model_validate_json(raw))
        return sorted(users, key=lambda user: user.username)

    async def get_user_by_token(self, token: str | None) -> User:
        if token is None:
            raise HTTPException(status_code=401, detail="Missing authorization token")
        user_id = await self._redis.get(f"session:{token}")
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid session")
        raw = await self._redis.get(f"user:id:{user_id}")
        if raw is None:
            raise HTTPException(status_code=401, detail="User not found")
        return User.model_validate_json(raw)

    async def _save_user_record(self, record: UserRecord) -> None:
        await self._redis.set(
            f"user:username:{record.user.username}",
            record.model_dump_json(),
        )
        await self._redis.set(f"user:id:{record.user.id}", record.user.model_dump_json())

    async def _save_session(self, token: str, user_id: str) -> None:
        await self._redis.set(f"session:{token}", user_id)
        await self._redis.sadd("sessions:index", token)


class RedisRoomStore:
    def __init__(
        self,
        redis: Redis,
        generator: QuestionGenerator,
        question_repository: QuestionRepository,
    ) -> None:
        self._redis = redis
        self._generator = generator
        self._question_repository = question_repository
        self._lock = asyncio.Lock()

    async def list_rooms(self) -> list[RoomSummary]:
        room_ids = await self._redis.smembers("rooms:index")
        rooms: list[RoomSummary] = []
        for room_id in room_ids:
            room = await self._load_room(room_id)
            if room is None:
                await self._redis.srem("rooms:index", room_id)
                continue
            changed = self._ensure_round_revealed(room)
            if changed:
                await self._save_room(room)
            rooms.append(self._to_summary(room))
        return sorted(rooms, key=lambda room: room.created_at, reverse=True)

    async def create_room(self, payload: CreateRoomRequest, user: User) -> RoomSummary:
        async with self._lock:
            room = Room(
                id=uuid4().hex[:8],
                title=payload.title,
                host_id=user.id,
                settings=RoomSettings(
                    category=payload.category,
                    difficulty=payload.difficulty,
                    time_limit=payload.time_limit,
                    max_players=payload.max_players,
                    question_count=payload.question_count,
                ),
                players=[
                    Player(
                        id=user.id,
                        nickname=user.nickname,
                        gender=user.gender,
                        is_host=True,
                        is_ready=False,
                    )
                ],
                scores={user.id: 0},
                created_at=datetime.now(timezone.utc),
            )
            await self._save_room(room)
            await self._redis.sadd("rooms:index", room.id)
            return self._to_summary(room)

    async def get_room_detail(self, room_id: str) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            changed = self._ensure_round_revealed(room)
            if changed:
                await self._save_room(room)
            return self._to_detail(room)

    async def get_room_summary(self, room_id: str) -> RoomSummary:
        async with self._lock:
            room = await self._must_load_room(room_id)
            changed = self._ensure_round_revealed(room)
            if changed:
                await self._save_room(room)
            return self._to_summary(room)

    async def join_room(self, room_id: str, user: User) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if room.status == "finished":
                raise HTTPException(status_code=400, detail="Game already finished")
            if len(room.players) >= room.settings.max_players and not any(
                player.id == user.id for player in room.players
            ):
                raise HTTPException(status_code=400, detail="Room is full")
            if any(player.id == user.id for player in room.players):
                changed = self._ensure_round_revealed(room)
                if changed:
                    await self._save_room(room)
                return self._to_detail(room)
            if any(player.nickname == user.nickname for player in room.players):
                raise HTTPException(status_code=400, detail="Nickname already in use")

            room.players.append(
                Player(
                    id=user.id,
                    nickname=user.nickname,
                    gender=user.gender,
                    is_ready=False,
                )
            )
            room.scores.setdefault(user.id, 0)
            changed = self._ensure_round_revealed(room)
            await self._save_room(room)
            if changed:
                await self._save_room(room)
            return self._to_detail(room)

    async def leave_room(self, room_id: str, user: User) -> RoomDetail | None:
        async with self._lock:
            room = await self._must_load_room(room_id)
            leaving_player = next(
                (player for player in room.players if player.id == user.id),
                None,
            )
            if leaving_player is None:
                raise HTTPException(status_code=404, detail="Player not in room")

            room.players = [player for player in room.players if player.id != user.id]
            room.scores.pop(user.id, None)
            if room.current_round is not None:
                room.current_round.submissions.pop(user.id, None)

            if not room.players:
                await self._delete_room(room_id)
                return None

            if room.host_id == user.id:
                next_host = room.players[0]
                room.host_id = next_host.id
                for player in room.players:
                    player.is_host = player.id == next_host.id

            if room.current_round and not room.current_round.revealed:
                if len(room.current_round.submissions) >= len(room.players):
                    self._reveal_round(room)

            self._ensure_round_revealed(room)
            await self._save_room(room)
            return self._to_detail(room)

    async def delete_room(self, room_id: str, user: User) -> None:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if user.username != "admin":
                raise HTTPException(status_code=403, detail="Only admin can delete the room")
            await self._delete_room(room_id)

    async def toggle_ready(self, room_id: str, user: User) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if room.status != "waiting":
                raise HTTPException(status_code=400, detail="Ready state can only change before the game starts")
            player = next((player for player in room.players if player.id == user.id), None)
            if player is None:
                raise HTTPException(status_code=404, detail="Player not in room")
            player.is_ready = not player.is_ready
            await self._save_room(room)
            return self._to_detail(room)

    async def reset_room(self, room_id: str) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            room.status = "waiting"
            room.round_number = 0
            room.current_round = None
            room.used_question_ids = []
            room.auto_advance_scheduled = False
            room.scores = {player.id: 0 for player in room.players}
            for player in room.players:
                player.is_ready = False
            await self._save_room(room)
            return self._to_detail(room)

    async def send_chat(self, room_id: str, user: User, payload: SendChatRequest) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if not any(player.id == user.id for player in room.players):
                raise HTTPException(status_code=403, detail="Join the room first")
            room.chat_messages.append(
                ChatMessage(
                    id=uuid4().hex,
                    user_id=user.id,
                    nickname=user.nickname,
                    body=payload.body.strip(),
                    created_at=datetime.now(timezone.utc),
                )
            )
            room.chat_messages = room.chat_messages[-100:]
            await self._save_room(room)
            return self._to_detail(room)

    async def start_room(self, room_id: str, user: User) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if room.host_id != user.id:
                raise HTTPException(status_code=403, detail="Only the host can start")
            if room.status == "playing" and room.current_round and not room.current_round.revealed:
                raise HTTPException(status_code=400, detail="Current round is still active")
            if room.round_number >= room.settings.question_count:
                raise HTTPException(status_code=400, detail="All questions already completed")
            if any(not player.is_ready for player in room.players):
                raise HTTPException(status_code=400, detail="All players must be ready")

            started_at = datetime.now(timezone.utc)
            room.status = "playing"
            room.round_number += 1
            room.auto_advance_scheduled = False
            question = await self._next_question_for_room(room)
            room.current_round = RoomRound(
                number=room.round_number,
                question=question,
                started_at=started_at,
                ends_at=started_at + timedelta(seconds=room.settings.time_limit),
            )
            await self._save_room(room)
            return self._to_detail(room)

    async def submit_answer(
        self,
        room_id: str,
        user: User,
        payload: SubmitAnswerRequest,
    ) -> RoomDetail:
        async with self._lock:
            room = await self._must_load_room(room_id)
            if not any(player.id == user.id for player in room.players):
                raise HTTPException(status_code=403, detail="Join the room first")
            round_state = room.current_round
            if room.status != "playing" or round_state is None:
                raise HTTPException(status_code=400, detail="No active round")

            changed = self._ensure_round_revealed(room)
            if changed:
                await self._save_room(room)
            round_state = room.current_round
            if round_state is None or round_state.revealed:
                raise HTTPException(status_code=400, detail="Round already ended")
            if user.id in round_state.submissions:
                raise HTTPException(status_code=400, detail="Answer already submitted")

            answer = payload.answer.strip()
            round_state.submissions[user.id] = answer
            if answer == round_state.question.answer:
                room.scores[user.id] = room.scores.get(user.id, 0) + 1
            if len(round_state.submissions) >= len(room.players):
                self._reveal_round(room)

            self._ensure_round_revealed(room)
            await self._save_room(room)
            return self._to_detail(room)

    async def expire_round(self, room_id: str, round_number: int) -> RoomDetail | None:
        async with self._lock:
            room = await self._load_room(room_id)
            if room is None:
                return None
            round_state = room.current_round
            if round_state is None or round_state.number != round_number or round_state.revealed:
                return None
            self._reveal_round(room)
            await self._save_room(room)
            return self._to_detail(room)

    async def should_schedule_auto_advance(self, room_id: str) -> bool:
        async with self._lock:
            room = await self._load_room(room_id)
            if room is None:
                return False
            round_state = room.current_round
            if round_state is None or not round_state.revealed:
                return False
            if room.round_number >= room.settings.question_count:
                room.status = "finished"
                await self._save_room(room)
                return False
            if room.auto_advance_scheduled:
                return False
            room.auto_advance_scheduled = True
            await self._save_room(room)
            return True

    async def auto_advance(self, room_id: str) -> RoomDetail | None:
        async with self._lock:
            room = await self._load_room(room_id)
            if room is None:
                return None
            if room.round_number >= room.settings.question_count:
                room.status = "finished"
                room.auto_advance_scheduled = False
                await self._save_room(room)
                return self._to_detail(room)
            room.auto_advance_scheduled = False
            question = await self._next_question_for_room(room)
            started_at = datetime.now(timezone.utc)
            room.round_number += 1
            room.status = "playing"
            room.current_round = RoomRound(
                number=room.round_number,
                question=question,
                started_at=started_at,
                ends_at=started_at + timedelta(seconds=room.settings.time_limit),
            )
            await self._save_room(room)
            return self._to_detail(room)

    async def _load_room(self, room_id: str) -> Room | None:
        raw = await self._redis.get(f"room:{room_id}")
        if raw is None:
            return None
        return Room.model_validate_json(raw)

    async def _next_question_for_room(self, room: Room) -> Question:
        question = await self._question_repository.fetch_question(
            category=room.settings.category,
            difficulty=room.settings.difficulty,
            exclude_ids=room.used_question_ids,
        )
        if question is None:
            question = await self._generator.generate(
                category=room.settings.category,
                difficulty=room.settings.difficulty,
            )
        if question.id is not None:
            room.used_question_ids.append(question.id)
        return question

    async def _must_load_room(self, room_id: str) -> Room:
        room = await self._load_room(room_id)
        if room is None:
            raise HTTPException(status_code=404, detail="Room not found")
        return room

    async def _save_room(self, room: Room) -> None:
        await self._redis.set(f"room:{room.id}", room.model_dump_json())

    async def _delete_room(self, room_id: str) -> None:
        await self._redis.delete(f"room:{room_id}")
        await self._redis.srem("rooms:index", room_id)

    def _ensure_round_revealed(self, room: Room) -> bool:
        round_state = room.current_round
        if round_state is None or round_state.revealed:
            return False
        now = datetime.now(timezone.utc)
        if now >= round_state.ends_at:
            self._reveal_round(room)
            return True
        return False

    def _reveal_round(self, room: Room) -> None:
        round_state = room.current_round
        if round_state is None or round_state.revealed:
            return
        round_state.revealed = True
        if round_state.number >= room.settings.question_count:
            room.status = "finished"

    def _to_summary(self, room: Room) -> RoomSummary:
        return RoomSummary(
            id=room.id,
            title=room.title,
            host_id=room.host_id,
            status=room.status,
            settings=room.settings,
            players=room.players,
            scores=room.scores,
            round_number=room.round_number,
            created_at=room.created_at,
            has_active_round=bool(room.current_round and not room.current_round.revealed),
        )

    def _to_detail(self, room: Room) -> RoomDetail:
        round_state = room.current_round
        if round_state is None:
            return RoomDetail(
                id=room.id,
                title=room.title,
                host_id=room.host_id,
                status=room.status,
                settings=room.settings,
                players=room.players,
                scores=room.scores,
                round_number=room.round_number,
                created_at=room.created_at,
                current_round=None,
                started_at=None,
                ends_at=None,
                revealed_answer=None,
                revealed_explanation=None,
                submissions={},
                chat_messages=room.chat_messages,
            )

        submission_results = {
            player_id: SubmissionResult(
                answer=answer,
                is_correct=answer == round_state.question.answer,
            )
            for player_id, answer in round_state.submissions.items()
        }
        return RoomDetail(
            id=room.id,
            title=room.title,
            host_id=room.host_id,
            status=room.status,
            settings=room.settings,
            players=room.players,
            scores=room.scores,
            round_number=room.round_number,
            created_at=room.created_at,
            current_round=PublicQuestion(
                prompt=round_state.question.prompt,
                choices=round_state.question.choices,
                explanation=round_state.question.explanation if round_state.revealed else None,
            ),
            started_at=round_state.started_at,
            ends_at=round_state.ends_at,
            revealed_answer=round_state.question.answer if round_state.revealed else None,
            revealed_explanation=round_state.question.explanation if round_state.revealed else None,
            submissions=submission_results,
            chat_messages=room.chat_messages,
        )


def parse_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    prefix = "Bearer "
    return authorization[len(prefix) :] if authorization.startswith(prefix) else authorization


redis_client: Redis | None = None
auth_store: RedisAuthStore | None = None
room_store: RedisRoomStore | None = None
question_generator = QuestionGenerator()
question_repository: QuestionRepository | None = None
connections = ConnectionManager()

app = FastAPI(title="Quiz Game API", version="0.4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def auth() -> RedisAuthStore:
    if auth_store is None:
        raise RuntimeError("Auth store not initialized")
    return auth_store


def rooms() -> RedisRoomStore:
    if room_store is None:
        raise RuntimeError("Room store not initialized")
    return room_store


def questions() -> QuestionRepository:
    if question_repository is None:
        raise RuntimeError("Question repository not initialized")
    return question_repository


@app.on_event("startup")
async def startup() -> None:
    global redis_client, auth_store, room_store, question_repository
    redis_url = os.getenv("REDIS_URL", "redis://redis:6379/0")
    database_url = os.getenv("DATABASE_URL", "postgresql://quiz:quiz@postgres:5432/quiz_game")
    redis_client = Redis.from_url(redis_url, decode_responses=True)
    question_repository = QuestionRepository(database_url)
    await question_repository.connect()
    auth_store = RedisAuthStore(redis_client)
    room_store = RedisRoomStore(redis_client, question_generator, question_repository)
    await auth_store.seed_default_admin()


@app.on_event("shutdown")
async def shutdown() -> None:
    if redis_client is not None:
        await redis_client.aclose()
    if question_repository is not None:
        await question_repository.close()


async def broadcast_lobby() -> None:
    await connections.broadcast_lobby(await rooms().list_rooms())


async def broadcast_room(room_id: str) -> None:
    try:
        detail = await rooms().get_room_detail(room_id)
    except HTTPException:
        return
    await connections.broadcast_room(room_id, detail)


async def broadcast_room_deleted(room_id: str) -> None:
    await connections.broadcast_room_deleted(room_id)


async def schedule_round_timeout(room_id: str, round_number: int, delay_seconds: int) -> None:
    await asyncio.sleep(delay_seconds)
    detail = await rooms().expire_round(room_id, round_number)
    if detail is None:
        return
    await broadcast_lobby()
    await broadcast_room(room_id)
    await maybe_schedule_auto_advance(room_id)


async def maybe_schedule_auto_advance(room_id: str) -> None:
    if not await rooms().should_schedule_auto_advance(room_id):
        return
    asyncio.create_task(schedule_auto_advance(room_id))


async def schedule_auto_advance(room_id: str) -> None:
    await asyncio.sleep(REVEAL_DELAY_SECONDS)
    detail = await rooms().auto_advance(room_id)
    if detail is None:
        return
    await broadcast_lobby()
    await broadcast_room(room_id)
    if detail.current_round and detail.ends_at and not detail.revealed_answer:
        asyncio.create_task(
            schedule_round_timeout(
                room_id,
                detail.round_number,
                detail.settings.time_limit,
            )
        )


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/auth/register", response_model=AuthResponse)
async def register(payload: AuthRequest) -> AuthResponse:
    return await auth().register(payload)


@app.post("/api/auth/login", response_model=AuthResponse)
async def login(payload: AuthRequest) -> AuthResponse:
    return await auth().login(payload)


@app.post("/api/auth/logout")
async def logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
    await auth().logout(parse_token(authorization))
    return {"status": "ok"}


@app.get("/api/auth/me", response_model=User)
async def me(authorization: str | None = Header(default=None)) -> User:
    return await auth().get_user_by_token(parse_token(authorization))


@app.get("/api/presence", response_model=PresenceResponse)
async def presence() -> PresenceResponse:
    return PresenceResponse(users=await auth().list_online_users())


@app.get("/api/rooms", response_model=list[RoomSummary])
async def list_rooms() -> list[RoomSummary]:
    return await rooms().list_rooms()


@app.post("/api/rooms", response_model=RoomSummary, status_code=201)
async def create_room(
    payload: CreateRoomRequest,
    authorization: str | None = Header(default=None),
) -> RoomSummary:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().create_room(payload, user)
    await broadcast_lobby()
    await broadcast_room(room.id)
    return room


@app.get("/api/rooms/{room_id}", response_model=RoomDetail)
async def get_room(room_id: str) -> RoomDetail:
    return await rooms().get_room_detail(room_id)


@app.post("/api/rooms/{room_id}/join", response_model=RoomDetail)
async def join_room(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().join_room(room_id, user)
    await broadcast_lobby()
    await broadcast_room(room_id)
    return room


@app.post("/api/rooms/{room_id}/leave")
async def leave_room(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().leave_room(room_id, user)
    await broadcast_lobby()
    if room is not None:
        await broadcast_room(room_id)
        await maybe_schedule_auto_advance(room_id)
    return {"status": "ok"}


@app.delete("/api/rooms/{room_id}")
async def delete_room(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    user = await auth().get_user_by_token(parse_token(authorization))
    await rooms().delete_room(room_id, user)
    await broadcast_room_deleted(room_id)
    await broadcast_lobby()
    return {"status": "ok"}


@app.post("/api/rooms/{room_id}/ready", response_model=RoomDetail)
async def toggle_ready(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().toggle_ready(room_id, user)
    await broadcast_lobby()
    await broadcast_room(room_id)
    return room


@app.post("/api/rooms/{room_id}/reset", response_model=RoomDetail)
async def reset_room(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().reset_room(room_id)
    await broadcast_lobby()
    await broadcast_room(room_id)
    return room


@app.post("/api/rooms/{room_id}/chat", response_model=RoomDetail)
async def send_chat(
    room_id: str,
    payload: SendChatRequest,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().send_chat(room_id, user, payload)
    await broadcast_room(room_id)
    return room


@app.post("/api/rooms/{room_id}/start", response_model=RoomDetail)
async def start_room(
    room_id: str,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().start_room(room_id, user)
    await broadcast_lobby()
    await broadcast_room(room_id)
    asyncio.create_task(
        schedule_round_timeout(room_id, room.round_number, room.settings.time_limit)
    )
    return room


@app.post("/api/rooms/{room_id}/submit", response_model=RoomDetail)
async def submit_answer(
    room_id: str,
    payload: SubmitAnswerRequest,
    authorization: str | None = Header(default=None),
) -> RoomDetail:
    user = await auth().get_user_by_token(parse_token(authorization))
    room = await rooms().submit_answer(room_id, user, payload)
    await broadcast_lobby()
    await broadcast_room(room_id)
    await maybe_schedule_auto_advance(room_id)
    return room


@app.post("/api/questions/generate", response_model=Question)
async def generate_question(payload: GenerateQuestionRequest) -> Question:
    question = await questions().fetch_question(payload.category, payload.difficulty, [])
    if question is not None:
        return question
    return await question_generator.generate(payload.category, payload.difficulty)


@app.websocket("/ws/lobby")
async def lobby_socket(websocket: WebSocket) -> None:
    await connections.connect_lobby(websocket)
    await websocket.send_json(
        {
            "type": "rooms_snapshot",
            "rooms": [
                room.model_dump(mode="json") for room in await rooms().list_rooms()
            ],
        }
    )
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await connections.disconnect_lobby(websocket)


@app.websocket("/ws/rooms/{room_id}")
async def room_socket(websocket: WebSocket, room_id: str) -> None:
    await connections.connect_room(room_id, websocket)
    try:
        await websocket.send_json(
            {
                "type": "room_snapshot",
                "room": (await rooms().get_room_detail(room_id)).model_dump(mode="json"),
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await connections.disconnect_room(room_id, websocket)
