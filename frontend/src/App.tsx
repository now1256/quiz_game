import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type Difficulty = "easy" | "medium" | "hard";
type Category = "상식" | "정처기";

type User = {
  id: string;
  username: string;
  nickname: string;
  gender: "male" | "female";
};

type Player = {
  id: string;
  nickname: string;
  gender: "male" | "female";
  is_host: boolean;
  is_ready: boolean;
};

type RoomSummary = {
  id: string;
  title: string;
  host_id: string;
  status: "waiting" | "playing" | "finished";
  settings: {
    category: string;
    difficulty: Difficulty;
    time_limit: number;
    max_players: number;
    question_count: number;
  };
  players: Player[];
  scores: Record<string, number>;
  round_number: number;
  created_at: string;
  has_active_round: boolean;
};

type RoomDetail = {
  id: string;
  title: string;
  host_id: string;
  status: "waiting" | "playing" | "finished";
  settings: {
    category: string;
    difficulty: Difficulty;
    time_limit: number;
    max_players: number;
    question_count: number;
  };
  players: Player[];
  scores: Record<string, number>;
  round_number: number;
  created_at: string;
  current_round: {
    prompt: string;
    choices: string[];
    explanation: string | null;
  } | null;
  started_at: string | null;
  ends_at: string | null;
  revealed_answer: string | null;
  revealed_explanation: string | null;
  submissions: Record<string, { answer: string; is_correct: boolean }>;
  chat_messages: Array<{
    id: string;
    user_id: string;
    nickname: string;
    body: string;
    created_at: string;
  }>;
};

type AuthResponse = {
  token: string;
  user: User;
};

type PresenceResponse = {
  users: User[];
};

type AuthMode = "login" | "register";

type AuthForm = {
  username: string;
  password: string;
  nickname: string;
  gender: "male" | "female";
};

type CreateRoomForm = {
  title: string;
  category: Category;
  difficulty: Difficulty;
  time_limit: number;
  max_players: number;
  question_count: number;
};

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
const WS_BASE_URL =
  import.meta.env.VITE_WS_BASE_URL ??
  API_BASE_URL.replace("http://", "ws://").replace("https://", "wss://");
const TOKEN_KEY = "quiz-game-token";
const USER_KEY = "quiz-game-user";

const initialAuthForm: AuthForm = {
  username: "",
  password: "",
  nickname: "",
  gender: "male",
};

const initialRoomForm: CreateRoomForm = {
  title: "",
  category: "상식",
  difficulty: "easy",
  time_limit: 20,
  max_players: 4,
  question_count: 5,
};

async function fetchJson<T>(
  path: string,
  init?: RequestInit,
  token?: string | null,
): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as
      | { detail?: string }
      | null;
    throw new Error(payload?.detail ?? "요청 처리에 실패했습니다.");
  }
  return (await response.json()) as T;
}

function readStoredUser(): User | null {
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export default function App() {
  const [rooms, setRooms] = useState<RoomSummary[]>([]);
  const [roomDetail, setRoomDetail] = useState<RoomDetail | null>(null);
  const [onlineUsers, setOnlineUsers] = useState<User[]>([]);
  const [selectedRoomId, setSelectedRoomId] = useState<string | null>(null);
  const [token, setToken] = useState<string | null>(
    () => window.localStorage.getItem(TOKEN_KEY),
  );
  const [user, setUser] = useState<User | null>(() => readStoredUser());
  const [authMode, setAuthMode] = useState<AuthMode>("login");
  const [authForm, setAuthForm] = useState<AuthForm>(initialAuthForm);
  const [roomForm, setRoomForm] = useState<CreateRoomForm>(initialRoomForm);
  const [answer, setAnswer] = useState("");
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chatInput, setChatInput] = useState("");
  const [authLoading, setAuthLoading] = useState(false);
  const [loading, setLoading] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  const [showSubmissionBubbles, setShowSubmissionBubbles] = useState(false);
  const [showResultOverlay, setShowResultOverlay] = useState(false);
  const [chatBubbles, setChatBubbles] = useState<Record<string, string>>({});
  const latestChatIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!token || selectedRoomId) {
      return;
    }

    const socket = new WebSocket(`${WS_BASE_URL}/ws/lobby`);
    socket.onmessage = (event) => {
      const payload = JSON.parse(event.data) as {
        type: "rooms_snapshot";
        rooms: RoomSummary[];
      };
      if (payload.type === "rooms_snapshot") {
        setRooms(payload.rooms);
      }
    };
    socket.onerror = () => {
      setError("로비 실시간 연결이 끊겼습니다.");
    };
    return () => socket.close();
  }, [token, selectedRoomId]);

  useEffect(() => {
    if (!token || !selectedRoomId) {
      setRoomDetail(null);
      return;
    }

    const socket = new WebSocket(`${WS_BASE_URL}/ws/rooms/${selectedRoomId}`);
    socket.onmessage = (event) => {
      const payload = JSON.parse(event.data) as
        | {
            type: "room_snapshot";
            room: RoomDetail;
          }
        | {
            type: "room_deleted";
            room_id: string;
          };
      if (payload.type === "room_snapshot") {
        setRoomDetail(payload.room);
      } else if (payload.type === "room_deleted") {
        setSelectedRoomId(null);
        setRoomDetail(null);
        setAnswer("");
        setError("방장이 방을 삭제했습니다. 로비로 이동합니다.");
      }
    };
    socket.onerror = () => {
      setError("방 실시간 연결이 끊겼습니다.");
    };
    return () => socket.close();
  }, [token, selectedRoomId]);

  useEffect(() => {
    if (!token) {
      setRooms([]);
      setRoomDetail(null);
      setOnlineUsers([]);
      return;
    }
    void loadRooms(token);
    void loadPresence();
  }, [token]);

  useEffect(() => {
    if (!roomDetail?.ends_at || roomDetail.revealed_answer) {
      setSecondsLeft(null);
      return;
    }

    const updateSeconds = () => {
      const diff = Math.max(
        0,
        Math.ceil((new Date(roomDetail.ends_at!).getTime() - Date.now()) / 1000),
      );
      setSecondsLeft(diff);
    };

    updateSeconds();
    const timer = window.setInterval(updateSeconds, 1000);
    return () => window.clearInterval(timer);
  }, [roomDetail?.ends_at, roomDetail?.revealed_answer]);

  useEffect(() => {
    if (!roomDetail?.revealed_answer) {
      setShowSubmissionBubbles(false);
      setShowResultOverlay(false);
      return;
    }

    setShowSubmissionBubbles(true);
    setShowResultOverlay(true);
    const timer = window.setTimeout(() => {
      setShowSubmissionBubbles(false);
      setShowResultOverlay(false);
    }, 5000);

    return () => window.clearTimeout(timer);
  }, [roomDetail?.round_number, roomDetail?.revealed_answer]);

  useEffect(() => {
    const latestMessage =
      roomDetail?.chat_messages[roomDetail.chat_messages.length - 1] ?? null;
    if (!latestMessage) {
      return;
    }
    if (latestChatIdRef.current === latestMessage.id) {
      return;
    }
    latestChatIdRef.current = latestMessage.id;
    setChatBubbles((current) => ({
      ...current,
      [latestMessage.user_id]: latestMessage.body,
    }));
    const timer = window.setTimeout(() => {
      setChatBubbles((current) => {
        const next = { ...current };
        delete next[latestMessage.user_id];
        return next;
      });
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [roomDetail?.chat_messages]);

  useEffect(() => {
    if (!token || selectedRoomId) {
      return;
    }
    void loadPresence();
    const timer = window.setInterval(() => {
      void loadPresence();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [token, selectedRoomId]);

  const joinedRoomIds = useMemo(
    () =>
      new Set(
        rooms
          .filter((room) => room.players.some((player) => player.id === user?.id))
          .map((room) => room.id),
      ),
    [rooms, user?.id],
  );

  async function loadRooms(activeToken: string) {
    setLoading(true);
    setError(null);
    try {
      setRooms(await fetchJson<RoomSummary[]>("/api/rooms", undefined, activeToken));
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "방 목록을 불러오지 못했습니다.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function loadPresence() {
    try {
      const response = await fetchJson<PresenceResponse>("/api/presence");
      setOnlineUsers(response.users);
    } catch {
      // Presence is secondary UI; keep existing view if refresh fails.
    }
  }

  const handleAuth = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAuthLoading(true);
    setError(null);
    try {
      const path =
        authMode === "login" ? "/api/auth/login" : "/api/auth/register";
      const body =
        authMode === "login"
          ? { username: authForm.username, password: authForm.password }
          : authForm;
      const response = await fetchJson<AuthResponse>(path, {
        method: "POST",
        body: JSON.stringify(body),
      });
      window.localStorage.setItem(TOKEN_KEY, response.token);
      window.localStorage.setItem(USER_KEY, JSON.stringify(response.user));
      setToken(response.token);
      setUser(response.user);
      setAuthForm(initialAuthForm);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "인증 처리에 실패했습니다.",
      );
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = () => {
    if (token) {
      void fetchJson("/api/auth/logout", { method: "POST" }, token).catch(() => undefined);
    }
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
    setToken(null);
    setUser(null);
    setSelectedRoomId(null);
    setRoomDetail(null);
    setError(null);
  };

  const handleCreateRoom = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!token) return;
    setError(null);
    try {
      const room = await fetchJson<RoomSummary>(
        "/api/rooms",
        { method: "POST", body: JSON.stringify(roomForm) },
        token,
      );
      setRoomForm(initialRoomForm);
      setShowCreateModal(false);
      setSelectedRoomId(room.id);
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "방 생성에 실패했습니다.",
      );
    }
  };

  const handleEnterRoom = async (roomId: string) => {
    if (!token) return;
    setError(null);
    try {
      await fetchJson<RoomDetail>(
        `/api/rooms/${roomId}/join`,
        { method: "POST" },
        token,
      );
      setSelectedRoomId(roomId);
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "방 참가에 실패했습니다.",
      );
    }
  };

  const handleStartRoom = async () => {
    if (!token || !selectedRoomId) return;
    setError(null);
    try {
      setAnswer("");
      await fetchJson<RoomDetail>(
        `/api/rooms/${selectedRoomId}/start`,
        { method: "POST" },
        token,
      );
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "게임 시작에 실패했습니다.",
      );
    }
  };

  const handleLeaveRoom = async () => {
    if (!token || !selectedRoomId) return;
    const confirmed = window.confirm("게임을 종료하고 방에서 나가시겠습니까?");
    if (!confirmed) {
      return;
    }
    setError(null);
    try {
      await fetchJson(
        `/api/rooms/${selectedRoomId}/leave`,
        { method: "POST" },
        token,
      );
      setSelectedRoomId(null);
      setRoomDetail(null);
      setAnswer("");
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "방 나가기에 실패했습니다.",
      );
    }
  };

  const handleToggleReady = async () => {
    if (!token || !selectedRoomId) return;
    setError(null);
    try {
      await fetchJson<RoomDetail>(
        `/api/rooms/${selectedRoomId}/ready`,
        { method: "POST" },
        token,
      );
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "준비 상태 변경에 실패했습니다.",
      );
    }
  };

  const handleResetRoom = async () => {
    if (!token || !selectedRoomId) return;
    setError(null);
    try {
      setAnswer("");
      await fetchJson<RoomDetail>(
        `/api/rooms/${selectedRoomId}/reset`,
        { method: "POST" },
        token,
      );
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "방 초기화에 실패했습니다.",
      );
    }
  };

  const handleDeleteRoom = async (roomId?: string) => {
    const targetRoomId = roomId ?? selectedRoomId;
    if (!token || !targetRoomId) return;
    const confirmed = window.confirm("방을 삭제하면 모든 참가자가 로비로 이동합니다. 계속하시겠습니까?");
    if (!confirmed) {
      return;
    }
    setError(null);
    try {
      await fetchJson(
        `/api/rooms/${targetRoomId}`,
        { method: "DELETE" },
        token,
      );
      setSelectedRoomId(null);
      setRoomDetail(null);
      setAnswer("");
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "방 삭제에 실패했습니다.",
      );
    }
  };

  const handleSendChat = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!token || !selectedRoomId) return;
    const body = chatInput.trim();
    if (!body) return;
    setError(null);
    try {
      await fetchJson<RoomDetail>(
        `/api/rooms/${selectedRoomId}/chat`,
        {
          method: "POST",
          body: JSON.stringify({ body }),
        },
        token,
      );
      setChatInput("");
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "채팅 전송에 실패했습니다.",
      );
    }
  };

  const handleSubmitAnswer = async (choice: string) => {
    if (!token || !selectedRoomId) return;
    setError(null);
    try {
      setAnswer(choice);
      await fetchJson<RoomDetail>(
        `/api/rooms/${selectedRoomId}/submit`,
        { method: "POST", body: JSON.stringify({ answer: choice }) },
        token,
      );
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "답 제출에 실패했습니다.",
      );
    }
  };

  if (!token || !user) {
    return (
      <main className="auth-page">
        <section className="auth-panel">
          <p className="eyebrow">Quiz Online</p>
          <h1>로그인 후 방에 참가하세요</h1>
          <p className="hero-copy">실시간 퀴즈 방에 참가해서 함께 플레이하세요.</p>
          <div className="auth-switch">
            <button
              className={authMode === "login" ? "" : "secondary"}
              onClick={() => setAuthMode("login")}
              type="button"
            >
              로그인
            </button>
            <button
              className={authMode === "register" ? "" : "secondary"}
              onClick={() => setAuthMode("register")}
              type="button"
            >
              회원가입
            </button>
          </div>
          <form className="room-form" onSubmit={handleAuth}>
            <label>
              아이디
              <input
                value={authForm.username}
                onChange={(event) =>
                  setAuthForm((current) => ({ ...current, username: event.target.value }))
                }
                required
              />
            </label>
            <label>
              비밀번호
              <input
                type="password"
                value={authForm.password}
                onChange={(event) =>
                  setAuthForm((current) => ({ ...current, password: event.target.value }))
                }
                required
              />
            </label>
            {authMode === "register" ? (
              <>
                <label>
                  닉네임
                  <input
                    value={authForm.nickname}
                    onChange={(event) =>
                      setAuthForm((current) => ({ ...current, nickname: event.target.value }))
                    }
                    required
                  />
                </label>
                <label>
                  성별
                  <select
                    value={authForm.gender}
                    onChange={(event) =>
                      setAuthForm((current) => ({
                        ...current,
                        gender: event.target.value as "male" | "female",
                      }))
                    }
                  >
                    <option value="male">남성</option>
                    <option value="female">여성</option>
                  </select>
                </label>
              </>
            ) : null}
            <button disabled={authLoading} type="submit">
              {authLoading ? "처리 중..." : authMode === "login" ? "로그인" : "회원가입"}
            </button>
          </form>
          {error ? <p className="error">{error}</p> : null}
        </section>
      </main>
    );
  }

  if (selectedRoomId && roomDetail) {
    const isHost = roomDetail.host_id === user.id;
    const alreadySubmitted = Boolean(roomDetail.submissions[user.id]);
    const currentPlayer = roomDetail.players.find((player) => player.id === user.id);
    const scoreboard = [...roomDetail.players].sort(
      (left, right) =>
        (roomDetail.scores[right.id] ?? 0) - (roomDetail.scores[left.id] ?? 0),
    );
    const allReady = roomDetail.players.every((player) => player.is_ready);
    const roundComplete =
      roomDetail.revealed_answer !== null ||
      roomDetail.round_number >= roomDetail.settings.question_count;
    const mySubmission = roomDetail.submissions[user.id];
    const overlayTone = mySubmission?.is_correct ? "correct" : "incorrect";
    const isFinished = roomDetail.status === "finished";
    const timeProgress = roomDetail.revealed_answer
      ? 100
      : Math.max(
          0,
          Math.min(
            100,
            ((secondsLeft ?? 0) / roomDetail.settings.time_limit) * 100,
          ),
        );

    return (
      <main className="room-page">
        <header className="room-shell-header">
          <button className="secondary" onClick={() => setSelectedRoomId(null)} type="button">
            로비로
          </button>
          <div>
            <p className="eyebrow">Room</p>
            <h1>{roomDetail.title}</h1>
          </div>
          <div className="topbar-actions">
            <div className="profile-chip">
              <strong>{user.nickname}</strong>
              <span>@{user.username}</span>
            </div>
            <button className="secondary" onClick={handleLogout} type="button">
              로그아웃
            </button>
            <button className="secondary" onClick={handleLeaveRoom} type="button">
              방 나가기
            </button>
          </div>
        </header>

        {error ? <p className="error">{error}</p> : null}

        <section className="room-shell">
          <aside className="room-sidebar panel">
            <div className="panel-header">
              <h2>참가자</h2>
              <p>
                {roomDetail.players.length}/{roomDetail.settings.max_players}명
              </p>
            </div>
            <div className="scoreboard">
              {scoreboard.map((player) => (
                <div className="player-card" key={player.id}>
                  {showSubmissionBubbles ? (
                    <div className="speech-bubble">
                      {roomDetail.submissions[player.id]?.answer ?? "미제출"}
                    </div>
                  ) : chatBubbles[player.id] ? (
                    <div className="speech-bubble chat">
                      {chatBubbles[player.id]}
                    </div>
                  ) : null}
                  <div className={`avatar-shell ${player.gender}`}>
                    <PlayerAvatar gender={player.gender} />
                  </div>
                  <strong>{player.nickname}</strong>
                  <p>{player.is_host ? "방장" : "참가자"}</p>
                  <div className={`ready-pill ${player.is_ready ? "ready" : "waiting"}`}>
                    {player.is_ready ? "준비완료" : "준비중"}
                  </div>
                  <span>{roomDetail.scores[player.id] ?? 0}점</span>
                </div>
              ))}
            </div>
          </aside>

          <section className="room-main panel">
            <div className="panel-header row-between">
              <div>
                <h2>
                  {roomDetail.settings.category}
                </h2>
                <p>
                  제한시간 {roomDetail.settings.time_limit}초 · 상태 {statusLabel(roomDetail.status)}
                </p>
                <p>
                  라운드 {roomDetail.round_number === 0 ? "대기" : `${roomDetail.round_number} / ${roomDetail.settings.question_count}`}
                </p>
                {roomDetail.status === "waiting" ? (
                  <p>{allReady ? "모든 참가자가 준비완료 상태입니다." : "모든 참가자가 준비완료여야 시작할 수 있습니다."}</p>
                ) : null}
              </div>
              <div className="room-action-group">
                {roomDetail.status === "waiting" ? (
                  <button
                    className={currentPlayer?.is_ready ? "secondary" : ""}
                    onClick={handleToggleReady}
                    type="button"
                  >
                    {currentPlayer?.is_ready ? "준비취소" : "준비완료"}
                  </button>
                ) : null}
                {isHost && roomDetail.round_number === 0 ? (
                  <button
                    disabled={
                      Boolean(roomDetail.current_round && !roomDetail.revealed_answer) ||
                      !allReady
                    }
                    onClick={handleStartRoom}
                    type="button"
                  >
                    {roomDetail.current_round && !roomDetail.revealed_answer
                      ? "새 문제 시작 불가"
                      : "게임 시작"}
                  </button>
                ) : null}
              </div>
            </div>

            {!roomDetail.current_round ? (
              <div className="empty-room-state">
                <h3>아직 시작되지 않았습니다</h3>
                <p>방장이 시작하면 여기서 문제가 표시됩니다.</p>
              </div>
            ) : (
              <div className="game-panel">
                <form className="chat-form" onSubmit={handleSendChat}>
                  <input
                    onChange={(event) => setChatInput(event.target.value)}
                    placeholder="채팅을 입력하면 참가자 옆에 잠깐 표시됩니다"
                    value={chatInput}
                  />
                  <button type="submit">전송</button>
                </form>

                <div className="question-header">
                  <div>
                    <p className="question-label">현재 문제</p>
                    <p className="muted">라운드 {roomDetail.round_number}</p>
                    <h3>{roomDetail.current_round.prompt}</h3>
                  </div>
                  <div className="timer-chip">
                    {roomDetail.revealed_answer ? "정답 공개" : `${secondsLeft ?? 0}초`}
                  </div>
                </div>

                <div className="timer-track" aria-hidden="true">
                  <div
                    className="timer-fill"
                    style={{ width: `${timeProgress}%` }}
                  />
                </div>

                <div className="choice-grid">
                  {roomDetail.current_round.choices.map((choice) => {
                    const isPicked =
                      answer === choice ||
                      roomDetail.submissions[user.id]?.answer === choice;
                    const isCorrect = roomDetail.revealed_answer === choice;
                    return (
                      <button
                        className={[
                          "choice-card",
                          isPicked ? "picked" : "",
                          isCorrect ? "correct" : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                        disabled={alreadySubmitted || Boolean(roomDetail.revealed_answer)}
                        key={choice}
                        onClick={() => void handleSubmitAnswer(choice)}
                        type="button"
                      >
                        {choice}
                      </button>
                    );
                  })}
                </div>

                {roomDetail.revealed_answer ? (
                  <div className="result-box">
                    <h3>정답: {roomDetail.revealed_answer}</h3>
                    <p>참가자 카드 옆에 제출 답안이 2초 동안 표시됩니다.</p>
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </section>

        {showResultOverlay && roomDetail.revealed_answer && !isFinished ? (
          <div className="result-overlay" role="presentation">
            <div className={`result-overlay-card ${overlayTone}`}>
              <p className="eyebrow">
                {mySubmission
                  ? mySubmission.is_correct
                    ? "Correct"
                    : "Incorrect"
                  : "No Answer"}
              </p>
              <h2>
                {mySubmission
                  ? mySubmission.is_correct
                    ? "정답입니다"
                    : "오답입니다"
                  : "미제출"}
              </h2>
              <p className="overlay-answer">정답: {roomDetail.revealed_answer}</p>
              <p>{roomDetail.revealed_explanation}</p>
            </div>
          </div>
        ) : null}

        {isFinished ? (
          <div className="result-overlay" role="presentation">
            <div className="result-overlay-card finished">
              <p className="eyebrow">Game Over</p>
              <h2>최종 순위</h2>
              <div className="final-ranking">
                {scoreboard.map((player, index) => (
                  <div className="final-rank-row" key={player.id}>
                    <strong>{index + 1}위</strong>
                    <span>{player.nickname}</span>
                    <em>{roomDetail.scores[player.id] ?? 0}점</em>
                  </div>
                ))}
              </div>
              <button onClick={handleResetRoom} type="button">
                확인
              </button>
            </div>
          </div>
        ) : null}
      </main>
    );
  }

  return (
    <main className="page">
      <section className="topbar">
        <div>
          <p className="eyebrow">Quiz Online</p>
          <h1>실시간 퀴즈 로비</h1>
        </div>
        <div className="topbar-actions">
          <div className="profile-chip">
            <strong>{user.nickname}</strong>
            <span>@{user.username}</span>
          </div>
          <button onClick={() => setShowCreateModal(true)} type="button">
            방 만들기
          </button>
          <button className="secondary" onClick={handleLogout} type="button">
            로그아웃
          </button>
        </div>
      </section>

      <section className="lobby-shell">
        <aside className="panel online-panel">
          <div className="panel-header">
            <h2>접속 중</h2>
            <p>{onlineUsers.length}명</p>
          </div>
          <div className="online-list">
            {onlineUsers.map((onlineUser) => (
              <div className="online-user" key={onlineUser.id}>
                <div className={`mini-avatar ${onlineUser.gender}`}>
                  <PlayerAvatar gender={onlineUser.gender} />
                </div>
                <div>
                  <strong>{onlineUser.nickname}</strong>
                  <p>@{onlineUser.username}</p>
                </div>
              </div>
            ))}
            {onlineUsers.length === 0 ? (
              <div className="empty-state">현재 접속 중인 사용자가 없습니다.</div>
            ) : null}
          </div>
        </aside>

        <section className="panel">
          <div className="panel-header row-between">
            <div>
              <h2>퀴즈 방 목록</h2>
              <p>원하는 방에 입장해 바로 게임을 시작할 수 있습니다.</p>
            </div>
            {loading ? <p className="muted">불러오는 중...</p> : null}
          </div>

          {error ? <p className="error">{error}</p> : null}

          <div className="room-list">
            {rooms.length === 0 && !loading ? (
              <div className="empty-state">아직 생성된 방이 없습니다.</div>
            ) : null}

            {rooms.map((room) => (
              <article className="room-card" key={room.id}>
                <div className="room-card-header">
                  <div>
                    <h3>{room.title}</h3>
                    <p>{room.settings.category}</p>
                  </div>
                  <span className="room-badge">{statusLabel(room.status)}</span>
                </div>

                <dl className="room-meta">
                  <div>
                    <dt>제한시간</dt>
                    <dd>{room.settings.time_limit}초</dd>
                  </div>
                  <div>
                    <dt>인원</dt>
                    <dd>
                      {room.players.length}/{room.settings.max_players}
                    </dd>
                  </div>
                  <div>
                    <dt>문제 수</dt>
                    <dd>{room.settings.question_count}문제</dd>
                  </div>
                  <div>
                    <dt>진행 상태</dt>
                    <dd>
                      {room.has_active_round
                        ? `라운드 ${room.round_number}/${room.settings.question_count} 진행중`
                        : room.round_number > 0
                          ? `라운드 ${room.round_number}/${room.settings.question_count} 종료`
                          : "대기"}
                    </dd>
                  </div>
                </dl>

                <div className="players">
                  {room.players.map((player) => (
                    <span className={player.is_host ? "host" : ""} key={player.id}>
                      {player.nickname}
                      {player.is_host ? " (방장)" : ""}
                    </span>
                  ))}
                </div>

                <div className="action-row">
                  <button onClick={() => void handleEnterRoom(room.id)} type="button">
                    {joinedRoomIds.has(room.id) ? "방으로 돌아가기" : "입장하기"}
                  </button>
                  {user.username === "admin" ? (
                    <button
                      className="secondary"
                      onClick={() => void handleDeleteRoom(room.id)}
                      type="button"
                    >
                      삭제
                    </button>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        </section>
      </section>

      {showCreateModal ? (
        <div className="modal-backdrop" onClick={() => setShowCreateModal(false)} role="presentation">
          <section className="modal-panel" onClick={(event) => event.stopPropagation()}>
            <div className="panel-header row-between">
              <div>
                <h2>방 만들기</h2>
                <p>새 퀴즈 방을 만들고 참가자를 기다리세요.</p>
              </div>
              <button className="secondary close-button" onClick={() => setShowCreateModal(false)} type="button">
                닫기
              </button>
            </div>
            <form className="room-form" onSubmit={handleCreateRoom}>
              <label>
                방 제목
                <input
                  value={roomForm.title}
                  onChange={(event) =>
                    setRoomForm((current) => ({ ...current, title: event.target.value }))
                  }
                  required
                />
              </label>
              <label>
                카테고리
                <select
                  value={roomForm.category}
                  onChange={(event) =>
                    setRoomForm((current) => ({
                      ...current,
                      category: event.target.value as Category,
                      difficulty: "easy",
                    }))
                  }
                >
                  <option value="상식">상식</option>
                  <option value="정처기">정처기</option>
                </select>
              </label>
              <div className="grid-two">
                <label>
                  최대 인원
                  <input
                    type="number"
                    min={2}
                    max={8}
                    value={roomForm.max_players}
                    onChange={(event) =>
                      setRoomForm((current) => ({
                        ...current,
                        max_players: Number(event.target.value),
                      }))
                    }
                    required
                  />
                </label>
              </div>
              <div className="grid-two">
                <label>
                  제한시간(초)
                  <input
                    type="number"
                    min={5}
                    max={120}
                    value={roomForm.time_limit}
                    onChange={(event) =>
                      setRoomForm((current) => ({
                        ...current,
                        time_limit: Number(event.target.value),
                      }))
                    }
                    required
                  />
                </label>
                <label>
                  문제 수
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={roomForm.question_count}
                    onChange={(event) =>
                      setRoomForm((current) => ({
                        ...current,
                        question_count: Number(event.target.value),
                      }))
                    }
                    required
                  />
                </label>
              </div>
              <button type="submit">방 생성</button>
            </form>
          </section>
        </div>
      ) : null}
    </main>
  );
}

function statusLabel(status: RoomSummary["status"]): string {
  if (status === "waiting") return "대기중";
  if (status === "playing") return "진행중";
  return "종료";
}

function PlayerAvatar({ gender }: { gender: "male" | "female" }) {
  if (gender === "female") {
    return (
      <svg viewBox="0 0 96 96" aria-hidden="true">
        <circle cx="48" cy="50" r="24" fill="#ffd7c9" />
        <path
          d="M24 44c0-17 11-28 24-28s24 11 24 28v10H24V44Z"
          fill="#b85b54"
        />
        <path
          d="M30 80c4-12 12-18 18-18s14 6 18 18"
          fill="none"
          stroke="#ffd7c9"
          strokeWidth="12"
          strokeLinecap="round"
        />
      </svg>
    );
  }

  return (
    <svg viewBox="0 0 96 96" aria-hidden="true">
      <circle cx="48" cy="50" r="24" fill="#ffd7c9" />
      <path
        d="M23 43c2-16 12-27 25-27s23 11 25 27l-3 3H26l-3-3Z"
        fill="#3f4c67"
      />
      <path
        d="M30 80c4-12 12-18 18-18s14 6 18 18"
        fill="none"
        stroke="#ffd7c9"
        strokeWidth="12"
        strokeLinecap="round"
      />
    </svg>
  );
}
